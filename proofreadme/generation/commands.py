"""Infer only bounded Maven invocations. This module never runs a command."""

from collections import defaultdict
from pathlib import PurePosixPath

from ..analysis.evidence import EvidenceStore, Execution, Fact
from ..analysis.records import relative
from .contract import Instruction, command_exclusion


def reactors(store: EvidenceStore) -> dict[str, set[str]]:
    """Only explicit <modules> edges join projects. A parent is not an aggregator."""
    projects = {
        f.module for f in store.facts if f.fact_type == "project" and f.usage == "build"
    }
    parents = {}
    for fact in store.facts:
        if fact.relation != "aggregates" or fact.module not in projects:
            continue
        child = fact.object
        if (
            child not in projects
            or child in parents
            or PurePosixPath(fact.module) not in PurePosixPath(child).parents
        ):
            return {}
        parents[child] = fact.module
    groups = defaultdict(set)
    for module in projects:
        root = module
        while root in parents:
            root = parents[root]
        groups[root].add(module)
    return groups


def inferred(store: EvidenceStore) -> list[Instruction]:
    """Recover the invocation directory, explicit profile and phase per reactor."""
    if not store.lifecycles or any(
        i.file == "pom.xml"
        or i.file.endswith("/pom.xml")
        or i.file.split("/")[-1] == "mvnw"
        or i.reason in {"unknown_maven_profile", "symlink", "unsafe_file"}
        for i in store.unresolved
    ):
        return []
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
    overrides = set(store.maven_overrides)
    output = []
    for root, members in sorted(reactors(store).items()):
        if any(
            str(ancestor) in overrides
            for name in members
            for ancestor in (PurePosixPath(name), *PurePosixPath(name).parents)
        ):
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
