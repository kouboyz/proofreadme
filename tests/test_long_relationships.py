"""Keep long Maven paths and directed claims intact in both diagram and text."""

from maven_sources import pom, verify, write

from proofreadme.analysis import analyze
from proofreadme.analysis.evidence import Fact
from proofreadme.generation.render import architecture
from proofreadme.verification.claims import relationships


def test_independent_edges_fit_mermaid_text_limit():
    # Separate declarations repeat 900 node IDs and push this graph over the limit.
    facts = [
        Fact(
            id=f"f_{i}",
            evidence_id=f"e_{i}",
            module=f"accounting-service-{i:04}",
            subject=f"accounting-service-{i:04}",
            object=f"accounting-storage-{i:04}",
            fact_type="module_dependency",
            relation="depends_on",
            scope="compile",
            usage="production",
        )
        for i in range(450)
    ]
    body = architecture(facts)
    diagram = body.removeprefix("```mermaid\n").partition("```")[0]
    assert len(diagram.encode("utf-16-le")) // 2 <= 50_000
    assert diagram.count(" -->") == 450
    assert relationships(body, facts)


def test_long_module_names(tmp_path, pipeline_syntax):
    source = "account-subscription-management/client"
    target = "invoice-processing-pipeline/common"
    pom(tmp_path, target)
    pom(
        tmp_path,
        source,
        parent=(
            "<dependencies><dependency><groupId>example</groupId>"
            "<artifactId>common</artifactId><version>1</version>"
            "</dependency></dependencies>"
        ),
    )
    write(
        tmp_path,
        f"{target}/src/main/java/demo/Value.java",
        "package demo; public class Value {}",
    )
    write(
        tmp_path,
        f"{source}/src/main/java/demo/App.java",
        "package demo; import demo.Value; public class App {}",
    )
    store = analyze(tmp_path)
    facts = [f for f in store.facts if f.relation in {"depends_on", "imports"}]
    assert len(facts) == 2
    result = verify(tmp_path, store)
    assert not result.report["issues"], result.report["syntax"]
    body = (
        result.files["README.md"].split("## アーキテクチャ\n\n")[1].split("\n\n## ")[0]
    )
    edge = '    m0 -->|"Maven 依存 (compile) / Java import"| m1'
    assert f'    m0["{source}"]\n    m1["{target}"]\n{edge}\n' in body
    assert body.endswith(
        f"- `{source}` から\n  `{target}` への\n  Maven 依存 (compile)、Java import"
    )
    assert max(map(len, body.splitlines())) <= 80
    assert relationships(body, facts)
    for altered in (
        body.replace(edge, '    m1 -->|"Maven 依存 (compile) / Java import"| m0'),
        body.replace(edge, edge + "\n" + edge),
        body.replace(edge, edge.replace("| m1", "| m2")),
        body.replace(f'    m1["{target}"]\n', ""),
        body.replace(f'["{target}"]', f'["{source}"]'),
        body.replace(" / Java import", ""),
        body.replace(f"`{target}`", f"`{source}`"),
        body.replace("、Java import", ""),
    ):
        assert not relationships(altered, facts)
