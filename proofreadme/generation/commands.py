"""Infer only bounded Maven invocations. This module never runs a command."""

from collections import defaultdict
from dataclasses import dataclass
from pathlib import PurePosixPath

from ..analysis.evidence import EvidenceStore, Execution, Fact
from ..analysis.records import relative
from ..analysis.settings import Setting
from .contract import Instruction, command_exclusion


def project_coordinates(store: EvidenceStore) -> dict[str, str]:
    return {
        f.module: f.object
        for f in store.facts
        if f.fact_type == "project" and f.usage == "build"
    }


def aggregation(store: EvidenceStore) -> tuple[dict[str, str], set[str]]:
    """Only explicit <modules> edges join projects. A parent is not an aggregator."""
    projects = project_coordinates(store)
    parents = {}
    ambiguous = set()
    for fact in store.facts:
        if fact.relation != "aggregates" or fact.module not in projects:
            continue
        child = fact.object
        if (
            child not in projects
            or child in parents
            or PurePosixPath(fact.module) not in PurePosixPath(child).parents
        ):
            ambiguous.add(fact.module)
            continue
        parents[child] = fact.module
    return parents, ambiguous


def reactors(store: EvidenceStore) -> dict[str, set[str]]:
    parents, _ = aggregation(store)
    groups = defaultdict(set)
    for module in project_coordinates(store):
        root = module
        while root in parents:
            root = parents[root]
        groups[root].add(module)
    return groups


def blocked_projects(store: EvidenceStore) -> dict[str, str]:
    """Keep a failure within its proven build component, never part of a reactor."""
    projects = project_coordinates(store)
    reasons = {}
    uncertain = set()
    for issue in store.unresolved:
        path = PurePosixPath(issue.file)
        if issue.reason in {"symlink", "unsafe_file"} or path.name == "mvnw":
            return dict.fromkeys(projects, "unsafe")
        if issue.reason == "unknown_module_target":
            return dict.fromkeys(projects, "unresolved_pom")
        if issue.reason == "unknown_maven_profile":
            return dict.fromkeys(projects, "unresolved_profile")
        if path.name != "pom.xml":
            continue
        module = str(path.parent)
        reasons.setdefault(module, "unresolved_pom")
        if issue.reason in {"profiles_not_evaluated", "unresolved_module"}:
            uncertain.add(module)
        if issue.reason == "profiles_not_evaluated":
            reasons[module] = "unresolved_profile"
    for plan in store.lifecycles:
        if plan.reason == "unresolved_profile":
            reasons[plan.module] = plan.reason

    _, ambiguous = aggregation(store)
    for owner in ambiguous:
        reasons.setdefault(owner, "unsupported_build")
    overrides = set(store.maven_overrides)
    if overrides:
        for module in projects:
            path = PurePosixPath(module)
            if any(str(ancestor) in overrides for ancestor in (path, *path.parents)):
                reasons.setdefault(module, "extra_settings")
    if not reasons:
        return {}

    # Track the whole connected component in both directions. A parent can be
    # outside a reactor, and dependencies can cross reactor boundaries.
    links = defaultdict(set)

    def connect(left: str, right: str):
        links[left].add(right)
        links[right].add(left)

    for fact in store.facts:
        if fact.relation in {
            "aggregates",
            "inherits",
            "depends_on",
            "imports",
            "imports_bom",
            "mentions_module",
        }:
            connect(fact.module, fact.object)
        if origin := store.dependency_origins.get(fact.id):
            for site in origin.management:
                if not site.file.startswith("maven:"):
                    connect(fact.module, str(PurePosixPath(site.file).parent))

    missing = reasons.keys() - projects.keys()
    if missing:
        # When even the coordinates of a local POM are unknown, a dependency
        # without a known local destination might refer to that broken input.
        coordinates = set(projects.values())
        for fact in store.facts:
            if (
                fact.relation == "declares_dependency"
                and fact.object not in coordinates
            ):
                reasons.setdefault(fact.module, "unknown_link")
    # A missing or uncertain POM may aggregate nested projects without
    # producing an edge (unselected profile, module path ending in pom.xml).
    uncertain.update(missing)
    if uncertain:
        for module in projects:
            for ancestor in PurePosixPath(module).parents:
                if str(ancestor) in uncertain:
                    connect(module, str(ancestor))

    pending = list(reasons)
    while pending:
        for other in links[pending.pop()]:
            if other not in reasons:
                reasons[other] = "linked_project"
                pending.append(other)
    return reasons


def inferred(store: EvidenceStore) -> list[Instruction]:
    """Recover the invocation directory, explicit profile and phase per reactor."""
    if not store.lifecycles:
        return []
    blocked = blocked_projects(store)
    plans = {p.module: p for p in store.lifecycles}
    aggregators = {f.module for f in store.facts if f.relation == "aggregates"}
    profiles = set(store.profile_modules) | {
        p.module for p in plans.values() if p.profile
    }
    tests = {
        src.module
        for src in store.files
        if src.language == "Java"
        and src.usage == "test"
        and (
            src.test_root
            or (
                src.module in plans
                and not plans[src.module].replaced_tests
                and (PurePosixPath(src.module) / "src/test/java")
                in PurePosixPath(src.file).parents
            )
        )
    }
    output = []
    for root, members in sorted(reactors(store).items()):
        if not members.isdisjoint(blocked):
            continue
        # Every shell token comes from a fixed vocabulary or a validated physical
        # directory/profile. Do not copy arbitrary XML goals, options or strings.
        if not all(relative(name) for name in members):
            continue
        profile = store.maven_profile if profiles & members else None
        launcher = "./mvnw" if root in store.wrappers else "mvn"
        grouped = defaultdict(list)
        for name in sorted(members):
            plan = plans.get(name)
            if plan is None or not plan.build:
                continue
            grouped["build", plan.build].append(name)
            if plan.test and (plan.explicit_test or name in tests):
                grouped["test", plan.test].append(name)
        for (section, goal), targets in sorted(grouped.items()):
            argv = [launcher]
            if set(targets) != members - aggregators:
                paths = [str(PurePosixPath(name).relative_to(root)) for name in targets]
                argv += ["-pl", ",".join(paths), "-am"]
            if profile:
                argv.append("-P" + profile)
            output.append(
                Instruction(
                    section=section,
                    origin="pom",
                    cwd=root,
                    argv=[*argv, goal],
                    targets=targets,
                )
            )
    return output


def applicable(store: EvidenceStore, fact: Fact, recipes: list[Instruction]) -> bool:
    """A command definition is neither an attestation nor an override of a skip."""
    argv = fact.command.argv
    goals = [arg for arg in argv[1:] if not arg.startswith("-")]
    if not goals or (argv[0] != "mvn" and fact.module not in store.wrappers):
        return False
    if fact.usage == "test":
        if goals[-1] != "test":
            return False
    elif goals[-1] not in {"package", "verify", "install"}:
        return False
    # A standalone command definition may have no POM. When there is a POM,
    # require an applicable phase and do not discard an explicitly chosen profile.
    if not any(f.build_tool == "Maven" for f in store.files):
        return True
    return any(
        row.section == fact.usage
        and fact.module in row.targets
        and not any(arg.startswith("-P") for arg in row.argv)
        and (fact.usage == "build" or row.argv[-1] == "test")
        for row in recipes
    )


def commands(store: EvidenceStore, *, executed: bool) -> list[Instruction]:
    """An authenticated outcome takes priority over a definition or inference."""
    result = []
    recipes = inferred(store)
    records = [
        f
        for f in store.facts
        if f.command and (executed or not isinstance(f.command, Execution))
    ]
    for section in ("build", "test"):
        for f in records:
            run = f.command
            if isinstance(run, Execution):
                if command_exclusion(f, section):
                    # Keep zero tests and failures visible, never replace them
                    # with a plausible-looking test command.
                    if f.usage == section or (
                        section == "test" and run.tests_run is not None
                    ):
                        break
                    continue
                origin = "execution"
            elif f.usage == section and applicable(store, f, recipes):
                origin = "definition"
            else:
                continue
            result.append(
                Instruction(
                    section=section,
                    origin=origin,
                    cwd=run.cwd,
                    argv=run.argv,
                    targets=[f.module],
                )
            )
            break
        else:
            result.extend(row for row in recipes if row.section == section)
    return result


def test_directories(store: EvidenceStore) -> dict[str, set[str]]:
    """A directory provides source location only, not test counts or results."""
    roots = defaultdict(set)
    for source in store.files:
        if source.language == "Java" and source.usage == "test":
            root = (
                PurePosixPath(source.test_root)
                if source.test_root
                else PurePosixPath(source.module) / "src/test/java"
            )
            if root in PurePosixPath(source.file).parents and relative(str(root)):
                roots[source.module].add(str(root))
    return roots


@dataclass(frozen=True)
class Omission:
    module: str
    reason: str
    settings: list[Setting]
    roots: list[str]


def documented_example(store, section, rows, executions):
    """A pinned example requires no explicit packaging or test source."""
    if (
        rows
        or executions
        or not store.documented_commands
        or store.modules != ["."]
        or len(store.lifecycles) != 1
        or store.lifecycles[0].reason != "unresolved_profile"
        or blocked_projects(store).get(".") != "unresolved_profile"
    ):
        return None
    return next(
        (
            cmd
            for cmd in store.documented_commands
            if (cmd == "mvn test") == (section == "test")
        ),
        None,
    )


def reason_counts(rows, fallback):
    if rows or len(fallback) < 2:
        return {}
    counts = defaultdict(int)
    for item in fallback:
        counts[item.reason] += 1
    return counts


def omissions(
    store: EvidenceStore, section: str, rows: list[Instruction]
) -> list[Omission]:
    """Cite declarations only where we withheld the corresponding procedure."""
    blocked = blocked_projects(store)
    plans = {p.module: p for p in store.lifecycles}
    # An aggregator is covered by the invocation of its reactor. A packaging
    # type without a supported lifecycle can still supply declarations.
    leaves = project_coordinates(store).keys() - {
        f.module for f in store.facts if f.relation == "aggregates"
    }
    covered = {m for row in rows for m in row.targets}
    testing = section == "test"
    roots = test_directories(store) if testing else {}
    sites = defaultdict(list)
    for setting in store.settings:
        if not testing and setting.kind != "junit_jupiter":
            sites[setting.module].append(setting)
    result = []
    for module in sorted((sites.keys() | roots.keys()) - covered):
        plan = plans.get(module)
        reason = blocked.get(module)
        if plan and getattr(plan, section) is None:
            reason = reason or plan.reason
        if plan is None and module in leaves:
            reason = reason or "unsupported_build"
        if reason is None or not relative(module):
            continue
        result.append(
            Omission(module, reason, sites[module], sorted(roots.get(module, ())))
        )
    return result


def local_instruction(store, section, rows, executions):
    """Offer one rooted example for a uniform set of standalone POMs."""
    if (
        rows
        or executions
        or store.maven_profile
        or store.maven_overrides
        or store.wrappers
    ):
        return None
    plans = store.lifecycles
    modules = {p.module for p in plans}
    if (
        not plans
        or modules != set(store.modules)
        or modules != set(project_coordinates(store))
        or any(not p.local_example or p.reason != "unresolved_profile" for p in plans)
        or any(
            i.reason
            in {
                "unsafe_file",
                "symlink",
                "unknown_module_target",
                "unknown_maven_profile",
                "unresolved_module",
                "unresolved_parent",
            }
            for i in store.unresolved
        )
        or any(
            f.relation in {"aggregates", "depends_on", "inherits"} for f in store.facts
        )
    ):
        return None
    if section == "test" and (
        not modules <= test_directories(store).keys()
        or any(p.local_example != "package-test" for p in plans)
    ):
        return None
    mod = min(modules)
    if not relative(mod):
        return None
    path = "pom.xml" if mod == "." else mod + "/pom.xml"
    phase = "test" if section == "test" else "package"
    label = "リポジトリ直下で実行する例です（POM の既定設定、実行未確認）。"
    if len(plans) > 1:
        label += "別のモジュールでは POM のパスを置き換えてください。"
    return f"{label}\n\n```sh\nmvn -f {path} -Plocal {phase}\n```"
