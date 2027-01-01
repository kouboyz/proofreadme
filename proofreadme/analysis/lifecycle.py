"""Closed Maven phase choices from effective project declarations, never a run."""

from __future__ import annotations

import re
from dataclasses import dataclass
from dataclasses import field as factory
from typing import TYPE_CHECKING, Literal

from pydantic import Field, model_validator

from ..models import Record
from .safety import safe

if TYPE_CHECKING:
    from collections.abc import Collection
    from xml.etree.ElementTree import Element

    from .maven import Project
    from .scanner import Snapshot

GROUP = "org.apache.maven.plugins"
PLUGINS = {"maven-surefire-plugin": "surefire", "maven-failsafe-plugin": "failsafe"}
SKIPS = {"skip", "skipTests", "skipExec", "skipITs"}
PROPERTIES = {
    "skipExec": "maven.test.skip.exec",
    "skipTests": "skipTests",
    "skipITs": "skipITs",
}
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
    local_example: Literal["package", "package-test"] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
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
    unit: bool = False
    surefire: bool = False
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


def _configuration(node: Element, values: dict[str, str]) -> None:
    """Merge individual switches in precedence order before resolving references."""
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
            values.setdefault(key, field(config, key))


def _plugins(project: Project, packaging: str):
    from .maven import compiler_inherited, field, resolve
    from .records import identifier

    paths = ("build/plugins", "build/pluginManagement/plugins")
    # Traverse nearest first. A non-inherited declaration also masks the
    # definition of the same key it received from a more distant ancestor.
    blocked = set()
    for owner in project.lineage():
        for profile, layer in reversed(list(owner.profiles.layers(owner.xml))):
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


@dataclass
class _Execution:
    switches: dict[str, str] = factory(default_factory=dict)
    phase: str | None = None
    goals: set[str] = factory(default_factory=set)

    def applicable(self, kind: str) -> bool:
        if kind == "surefire":
            return self.phase in {None, "test"} and "test" in self.goals
        if self.phase is not None and self.goals != {self.phase}:
            return False
        return bool(self.goals & {"integration-test", "verify"})


def _bindings(project: Project, plugins, sources: list[LifecycleSource]) -> _Bindings:
    from .maven import compiler_inherited, field

    # Surefire is bound by the standard lifecycle. Failsafe management is
    # effective only when an active plugin declaration selects that plugin.
    active = {kind for _, _, managed, kind, _ in plugins if not managed}
    state = _Bindings(surefire="surefire" in active)
    defaults = {"surefire": {}, "failsafe": {}}
    # Only the standard execution has an implicit test goal. Extra executions
    # need a goal of their own and cannot disable another execution by ID.
    executions = {("surefire", "default-test"): _Execution(goals={"test"})}
    blocked = set()
    # Preserve child-before-parent and active-profile-before-base order within
    # each source. Even an inherited active plugin precedes managed defaults.
    for owner, profile, managed, kind, plugin in sorted(plugins, key=lambda p: p[2]):
        if kind == "failsafe" and kind not in active:
            continue
        sources.append(
            LifecycleSource(
                file=owner.source.file, kind=kind, profile=profile, managed=managed
            )
        )
        _configuration(plugin, defaults[kind])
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
            binding = executions.setdefault((kind, label), _Execution())
            _configuration(execution, binding.switches)
            if binding.phase is None and execution.find("phase") is not None:
                binding.phase = field(execution, "phase")
            binding.goals.update(
                (node.text or "").strip()
                for node in execution.findall("goals/goal")
                if not len(node)
            )

    # This also affects compilation, independently of the two test plugins.
    if "maven.test.skip" in project.properties and _flag(
        "${maven.test.skip}", project, sources
    ):
        return state
    for (kind, _), binding in executions.items():
        # An unbound execution cannot affect other executions, even when
        # its private switches refer to unavailable properties.
        if not binding.applicable(kind):
            continue
        # The execution's settings are more specific than plugin-wide settings.
        parameters = defaults[kind] | binding.switches
        for parameter, prop in PROPERTIES.items():
            if prop in project.properties and (
                kind == "failsafe" or parameter != "skipITs"
            ):
                parameters.setdefault(parameter, "${" + prop + "}")
        if any(_flag(value, project, sources) for value in parameters.values()):
            continue
        if kind == "surefire":
            state.unit = True
            continue
        state.run |= "integration-test" in binding.goals
        state.verify |= "verify" in binding.goals
    return state


def lifecycle(
    project: Project, snapshot: Snapshot, local_projects: Collection[str] = ()
) -> Lifecycle | None:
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
            local_example=local_example(project, snapshot, local_projects)
            if reason == "unresolved_profile"
            else None,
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
    if flags.run and flags.verify:
        return result(test="verify", explicit_test=True)
    if flags.unit:
        return result(test="test", explicit_test=flags.surefire)
    return result(reason="skipped")


def local_example(project, snapshot, local_projects):
    """A declaration-only example, never an effective profile or a CI result."""
    from .maven import dependency_key, local_name

    if snapshot.maven_profile or snapshot.maven_overrides or snapshot.wrappers:
        return None
    rows = project.xml.findall("profiles/profile")
    ids = [(r.findtext("id") or "").strip() for r in rows]
    defaults = [
        r
        for r in rows
        if (r.findtext("activation/activeByDefault") or "").strip().lower() == "true"
    ]
    if (
        len(defaults) != 1
        or (defaults[0].findtext("id") or "").strip() != "local"
        or len(defaults[0].find("activation")) != 1
        or len(set(ids)) != len(ids)
        or any(
            len(r.findall("id")) != 1
            or len(r.findall("activation")) > 1
            or len(r.findall("activation/activeByDefault")) > 1
            for r in rows
        )
        or not all(ids)
        or len(project.xml.findall("profiles")) != 1
    ):
        return None
    # Ordinary dependencies may use versions supplied only by the local
    # profile. Check both layers by group and artifact even without depends_on.
    if local_projects:
        try:
            if any(
                dependency_key(node, project) in local_projects
                for layer in (project.xml, defaults[0])
                for node in layer.findall("dependencies/dependency")
            ):
                return None
        except ValueError:
            return None
    tests = True
    for owner in project.lineage():
        if owner is not project and any(
            (p.findtext("id") or "").strip() == "local"
            for p in owner.xml.findall("profiles/profile")
        ):
            return None
        for layer in [owner.xml, *owner.xml.findall("profiles/profile")]:
            if owner.source.file not in snapshot.parent_contents and (
                layer.find("modules") is not None
                or layer.find("build/extensions") is not None
                or layer.find("build/plugins/plugin/extensions") is not None
            ):
                return None
            if layer.find("build/testSourceDirectory") is not None or any(
                layer.find("properties/" + key) is not None
                for key in (*PROPERTIES.values(), "maven.test.skip")
            ):
                tests = False
            for plugin in layer.findall("build/plugins/plugin") + layer.findall(
                "build/pluginManagement/plugins/plugin"
            ):
                if (plugin.findtext("artifactId") or "").strip() in PLUGINS and (
                    any(local_name(n) in SKIPS for n in plugin.iter())
                    or plugin.find("executions") is not None
                ):
                    tests = False
    return "package-test" if tests else "package"
