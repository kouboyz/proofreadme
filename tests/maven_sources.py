"""Shared synthetic Maven projects. No builds or execution attestations."""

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


def verify(root, store, saved=None):
    target = {
        "repository": "local",
        "commit": "1" * 40,
        "snapshot": store.snapshot,
        "modules": store.modules,
        "profile": "default",
        "environment": "synthetic",
    }
    context = Context(target=target, source=target, execution=None)
    return run_verification(root, context, from_dir=saved)
