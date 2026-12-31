"""Closed Maven phase choices from effective project declarations, never a run."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from pydantic import Field, model_validator

from ..models import Record
from .safety import safe

if TYPE_CHECKING:
    from xml.etree.ElementTree import Element

    from .maven import Project
    from .scanner import Snapshot

GROUP = "org.apache.maven.plugins"
PLUGINS = {"maven-surefire-plugin": "surefire", "maven-failsafe-plugin": "failsafe"}
SKIPS = {"skip", "skipTests", "skipExec", "skipITs"}
PROPERTIES = ("maven.test.skip", "maven.test.skip.exec", "skipTests", "skipITs")
SourceKind = Literal[
    "packaging", "default_jar", "profile", "property", "surefire", "failsafe"
]


class LifecycleSource(Record):
    file: str
    kind: SourceKind
    profile: int | None = Field(default=None, ge=1)
    managed: bool = Field(default=False, exclude_if=lambda value: not value)


class Lifecycle(Record):
    module: str
    packaging: Literal["jar", "war"]
    build: Literal["package"] | None
    test: Literal["test", "verify"] | None
    explicit_test: bool
    replaced_tests: bool = Field(default=False, exclude_if=lambda v: not v)
    profile: str | None
    reason: (
        Literal[
            "unresolved_profile", "unsupported_build", "unresolved_tests", "skipped"
        ]
        | None
    )
    sources: list[LifecycleSource] = Field(min_length=1)

    @model_validator(mode="after")
    def check(self):
        from .evidence import check_profile
        from .records import relative

        check_profile(self.profile)
        if not relative(self.module):
            raise ValueError("invalid lifecycle module")
        plugins = {s.kind for s in self.sources if not s.managed}
        if (
            self.sources[0].kind not in {"packaging", "default_jar"}
            or (self.sources[0].kind == "default_jar" and self.packaging != "jar")
            or bool(self.profile) != ("profile" in plugins)
            or bool(self.reason) != (self.test is None)
            or (self.build is None)
            != (self.reason in {"unresolved_profile", "unsupported_build"})
            or self.explicit_test
            != (self.test == "verify" or self.test == "test" and "surefire" in plugins)
            or self.test == "verify"
            and "failsafe" not in plugins
        ):
            raise ValueError("inconsistent lifecycle")
        for source in self.sources:
            if not (
                (relative(source.file) and source.file.split("/")[-1] == "pom.xml")
                or (
                    safe(source.file)
                    and re.fullmatch(r"maven:(?:[\w.-]+:){2}[\w.-]+", source.file)
                )
            ):
                raise ValueError("invalid lifecycle source")
        return self


# Explicitly activated profiles may contain this small subset of <build>.
# Unknown settings must stay in the resolver's profiles_not_evaluated path.
PROFILE_BUILD = {
    "build": {"plugins"},
    "plugins": {"plugin"},
    "plugin": {
        "groupId",
        "artifactId",
        "version",
        "configuration",
        "executions",
        "inherited",
    },
    "executions": {"execution"},
    "execution": {"id", "phase", "inherited", "goals", "configuration"},
    "goals": {"goal"},
    "configuration": SKIPS,
}


def lifecycle_build(build: Element) -> bool:
    """Recognize ordinary Surefire/Failsafe bindings, never arbitrary XML goals."""
    from .maven import field, mixed_content
    from .records import identifier

    for node in build.iter():
        if node.attrib:
            return False
        if node.tag not in PROFILE_BUILD:
            value = (node.text or "").strip()
            if len(node) or not value:
                return False
            if node.tag == "inherited" and value.lower() not in {"true", "false"}:
                return False
            if node.tag == "id" and not identifier(value):
                return False
            continue
        tags = {child.tag for child in node}
        if mixed_content(node) or not tags <= PROFILE_BUILD[node.tag]:
            return False
        if node.tag not in {"plugins", "executions", "goals"} and len(tags) != len(
            node
        ):
            return False
    seen = set()
    for plugin in build.findall("plugins/plugin"):
        aid = field(plugin, "artifactId")
        if (
            aid not in PLUGINS
            or aid in seen
            or field(plugin, "groupId", GROUP) != GROUP
        ):
            return False
        seen.add(aid)
        allowed = (
            {"test"} if PLUGINS[aid] == "surefire" else {"integration-test", "verify"}
        )
        executions = set()
        for execution in plugin.findall("executions/execution"):
            label = field(execution, "id", "default")
            phase = field(execution, "phase")
            goals = [goal.text.strip() for goal in execution.findall("goals/goal")]
            if (
                label in executions
                or not set(goals) <= allowed
                or phase
                and phase not in allowed
            ):
                return False
            executions.add(label)
    return bool(seen)


@dataclass
class _Bindings:
    unit: bool = True
    surefire: bool = False
    integration: bool = True
    run: bool = False
    verify: bool = False


def _flag(value: str, project: Project, sources: list[LifecycleSource]) -> bool:
    """Resolve only booleans and whole references to declared POM properties."""
    from .maven import MAX_INTERPOLATION

    for _ in range(MAX_INTERPOLATION):
        if value.lower() in {"true", "false"}:
            return value.lower() == "true"
        match = re.fullmatch(r"\$\{([\w.-]+)\}", value)
        if not match or match[1].startswith(
            ("project.", "pom.", "env.", "settings.", "session.")
        ):
            break
        prop = project.properties.get(match[1])
        if prop is None:
            break
        value, origin = prop
        site = LifecycleSource(file=origin.file, kind="property")
        if site not in sources:
            sources.append(site)
    raise ValueError("ambiguous test switch")


def _configuration(node, kind, project, state, sources):
    from .maven import field, local_name

    configs = node.findall("configuration")
    if len(configs) > 1:
        raise ValueError("duplicate configuration")
    for config in configs:
        if config.attrib or any(
            n.tag != local_name(n) and local_name(n) in SKIPS for n in config
        ):
            raise ValueError("unsupported merge")
        for key in sorted(SKIPS):
            if config.find(key) is None:
                continue
            if config.find(key).attrib:
                raise ValueError("unsupported switch")
            if _flag(field(config, key), project, sources):
                if kind == "surefire":
                    state.unit = False
                else:
                    state.integration = False


def _plugins(project: Project, packaging: str):
    from .maven import compiler_inherited, field, resolve
    from .records import identifier

    paths = ("build/plugins", "build/pluginManagement/plugins")
    # Traverse nearest first. A non-inherited declaration also masks the
    # definition of the same key it received from a more distant ancestor.
    blocked = set()
    for owner in project.lineage():
        for profile, layer in owner.profiles.layers(owner.xml):
            for path in paths:
                if len(layer.findall(path)) > 1:
                    raise ValueError("duplicate plugin list")
                seen = set()
                for plugin in layer.findall(path + "/plugin"):
                    aid = resolve(field(plugin, "artifactId"), project.properties)
                    group = resolve(field(plugin, "groupId", GROUP), project.properties)
                    if not identifier(aid) or not identifier(group):
                        raise ValueError("unresolved plugin")
                    if group != GROUP or (path, aid) in blocked:
                        continue
                    if owner is not project and not compiler_inherited(plugin):
                        blocked.add((path, aid))
                        continue
                    if aid == f"maven-{packaging}-plugin":
                        _check_package(plugin, packaging)
                    if aid not in PLUGINS:
                        continue
                    if (
                        aid in seen
                        or plugin.attrib
                        or len(plugin.findall("executions")) > 1
                    ):
                        raise ValueError("ambiguous plugin")
                    seen.add(aid)
                    yield owner, profile, path != paths[0], PLUGINS[aid], plugin


def _check_package(plugin: Element, packaging: str) -> None:
    from .maven import field, plugin_configurations

    for config in plugin_configurations(plugin):
        if any(
            field(config, key, "false").lower() != "false"
            for key in ("skip", "skipIfEmpty")
        ):
            raise ValueError("conditional packaging")
    for execution in plugin.findall("executions/execution"):
        if (
            field(execution, "id") == f"default-{packaging}"
            and field(execution, "phase", "package") != "package"
        ):
            raise ValueError("disabled packaging")


def _bindings(project: Project, plugins, sources: list[LifecycleSource]) -> _Bindings:
    from .maven import compiler_inherited, field

    state = _Bindings()
    for key in PROPERTIES:
        if key in project.properties and _flag("${" + key + "}", project, sources):
            if key != "skipITs":
                state.unit = False
            state.integration = False

    blocked = set()
    for owner, profile, managed, kind, plugin in plugins:
        sources.append(
            LifecycleSource(
                file=owner.source.file, kind=kind, profile=profile, managed=managed
            )
        )
        if kind == "surefire" and not managed:
            state.surefire = True
        _configuration(plugin, kind, project, state, sources)
        seen = set()
        for execution in plugin.findall("executions/execution"):
            label = field(execution, "id", "default")
            key = (kind, managed, label)
            if key in blocked:
                continue
            if owner is not project and not compiler_inherited(execution):
                blocked.add(key)
                continue
            if (
                label in seen
                or not label
                or execution.attrib
                or len(execution.findall("goals")) > 1
            ):
                raise ValueError("ambiguous plugin execution")
            seen.add(label)
            _configuration(execution, kind, project, state, sources)
            phase = field(execution, "phase")
            if kind == "surefire":
                if phase and phase != "test":
                    state.unit = False
                continue
            goals = {
                (node.text or "").strip()
                for node in execution.findall("goals/goal")
                if not len(node)
            }
            if (phase and phase not in {"integration-test", "verify"}) or any(
                phase and phase != goal for goal in goals
            ):
                state.integration = False
            # Managed executions alone do not bind Failsafe to the lifecycle.
            if not managed:
                state.run |= "integration-test" in goals
                state.verify |= "verify" in goals
    return state


def lifecycle(project: Project, snapshot: Snapshot) -> Lifecycle | None:
    """Return a phase binding. Default test still requires independent test evidence."""
    from .maven import field
    from .records import relative

    source = project.source
    if (
        source.usage != "build"
        or not relative(source.file)
        or source.file not in snapshot.contents
        or any(not safe(o.gav) or not safe(o.source.file) for o in project.lineage())
    ):
        return None
    try:
        packaging = field(project.xml, "packaging", "jar")
    except ValueError:
        return None
    if packaging not in {"jar", "war"}:
        return None
    explicit = project.xml.find("packaging") is not None
    sources = [
        LifecycleSource(
            file=source.file, kind="packaging" if explicit else "default_jar"
        )
    ]
    profile = None

    def result(*, test=None, explicit_test=False, reason=None):
        return Lifecycle(
            module=source.module,
            packaging=packaging,
            build=None
            if reason in {"unresolved_profile", "unsupported_build"}
            else "package",
            test=test,
            explicit_test=explicit_test,
            replaced_tests=any(
                owner.xml.find("build/testSourceDirectory") is not None
                for owner in project.lineage()
            ),
            profile=profile,
            reason=reason,
            sources=sources,
        )

    for owner in project.lineage():
        if owner.profiles.unresolved:
            return result(reason="unresolved_profile")
        if owner.profiles.selected:
            index, _ = owner.profiles.selected
            profile = snapshot.maven_profile
            sources.append(
                LifecycleSource(file=owner.source.file, kind="profile", profile=index)
            )
        for _, layer in owner.profiles.layers(owner.xml):
            if (
                len(layer.findall("build")) > 1
                or layer.find("build/extensions") is not None
                or layer.find("build/plugins/plugin/extensions") is not None
                or (owner is project and layer.find("modules") is not None)
            ):
                return result(reason="unsupported_build")
    try:
        plugins = list(_plugins(project, packaging))
    except ValueError:
        return result(reason="unsupported_build")
    try:
        flags = _bindings(project, plugins, sources)
    except ValueError:
        return result(reason="unresolved_tests")
    if flags.integration and flags.run and flags.verify:
        return result(test="verify", explicit_test=True)
    if flags.unit:
        return result(test="test", explicit_test=flags.surefire)
    return result(reason="skipped")
