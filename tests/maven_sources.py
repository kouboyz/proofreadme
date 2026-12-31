"""Shared synthetic Maven projects. No builds or execution attestations."""

import hashlib
import socket

import pytest

from proofreadme.verification import Context, run_verification


def write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def pom(root, module, build="", parent="", *, packaging=None):
    declaration = f"<packaging>{packaging}</packaging>" if packaging else ""
    write(
        root,
        f"{module}/pom.xml",
        f"""<project xmlns="http://maven.apache.org/POM/4.0.0">
      <modelVersion>4.0.0</modelVersion>{parent}
      <groupId>example</groupId><artifactId>{module.split("/")[-1]}</artifactId>
      <version>1</version>{declaration}<build>{build}</build></project>""",
    )


def helper(*paths, goal="add-test-source"):
    sources = "".join(f"<source>{path}</source>" for path in paths)
    return f"""<plugins><plugin>
      <groupId>org.codehaus.mojo</groupId><artifactId>build-helper-maven-plugin</artifactId>
      <executions><execution>
        <goals><goal>{goal}</goal></goals>
        <configuration><sources>{sources}</sources></configuration>
      </execution></executions></plugin></plugins>"""


def offline_parents(tmp_path, monkeypatch):
    from proofreadme import parent_poms

    def offline(*args, **kwargs):
        pytest.fail("network in analysis")

    monkeypatch.setattr(socket, "socket", offline)
    repo = tmp_path / "src"
    cache = tmp_path / "parents"
    repo.mkdir()
    cache.mkdir()
    approved = {}
    monkeypatch.setattr(parent_poms, "pins", lambda: approved)

    def pin(name, body):
        gav = f"org.demo:{name}:1"
        sha = hashlib.sha256(body.encode()).hexdigest()
        approved[gav] = parent_poms.ParentPin(
            gav=gav,
            sha256=sha,
            url=f"https://repo.maven.apache.org/maven2/org/demo/{name}/1/{name}-1.pom",
        )
        path = cache / f"{sha}.pom"
        path.write_text(body)
        return path

    return repo, cache, pin


def verify(root, store, saved=None, *, parent_cache=None):
    target = {
        "repository": "local",
        "commit": "1" * 40,
        "snapshot": store.snapshot,
        "modules": store.modules,
        "profile": "default",
        "environment": "synthetic",
    }
    context = Context(target=target, source=target, execution=None)
    # These fixtures exercise legacy generate(store) artifacts without a binding.
    return run_verification(
        root, context, from_dir=saved, parent_cache=parent_cache, bind_context=False
    )
