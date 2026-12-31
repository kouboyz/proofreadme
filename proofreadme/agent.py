"""Local stdin/stdout exchange with the user's existing, approved session."""

import json
import sys
from importlib.resources import files
from pathlib import Path

from .analysis.batch_store import analyze_flow
from .generation import generate_baseline
from .generation.ai import reconstruct
from .generation.descriptions import DESCRIPTION_LIMIT, Reply, build_request
from .generation.selection import prepare
from .generation.templates import plan
from .models import unique_keys
from .single import describe, destination, persist

HOSTS = {"codex": ".agents", "claude": ".claude", "copilot": ".copilot"}
LIMIT = 256 * 1024


def install(host):
    root = Path.home() / HOSTS[host] / "skills" / "proofreadme"
    if any(p.is_symlink() for p in (root, *root.parents)):
        raise ValueError("unsafe skill path")
    root.mkdir(parents=True, mode=0o700)
    path = root / "SKILL.md"
    with path.open("xb") as f:
        f.write(files("proofreadme").joinpath("SKILL.md").read_bytes())
    return {"skill": str(path)}


def decode(text):
    if len(text.encode()) > LIMIT:
        raise ValueError("oversized response")
    try:
        return Reply.model_validate(json.loads(text, object_pairs_hook=unique_keys))
    except RecursionError:
        raise ValueError("invalid response") from None


def exchange(repo, template=None, *, reply=None, output=None):
    layout = plan(template) if template else None
    store, flow = analyze_flow(repo)
    audit, _ = generate_baseline(store)
    request = build_request(repo, store, flow, layout, audit, None)
    rows = sum(
        request["limit"] if field["target"] == "features" else 1
        for field in request["fields"]
    )
    if rows > DESCRIPTION_LIMIT:
        raise ValueError("too many descriptions")
    if len(json.dumps(request, ensure_ascii=False, indent=2).encode()) >= LIMIT:
        raise ValueError("oversized request")
    if reply is None:
        return request
    if reply.request_id != request["request_id"]:
        raise ValueError("stale response")
    pool = prepare(store)
    count = request["limit"]
    if (
        len(reply.features) != count
        or len(set(reply.features)) != count
        or any(i < 1 or i > len(pool.candidates) for i in reply.features)
    ):
        raise ValueError("invalid selection")
    if count:
        audit = reconstruct(store, pool, "features", {"features": reply.features})
    preview, files_out = describe(store, flow, layout, audit, request, reply)
    preview.method = "agent"
    return persist(
        destination(repo, output), store, flow, preview, files_out, inferences=0
    )


def add_commands(commands):
    parser = commands.add_parser("agent", help="現在の会話と標準入出力で連携")
    modes = parser.add_subparsers(dest="mode", required=True)
    for mode in ("prepare", "render"):
        p = modes.add_parser(mode)
        p.add_argument("--repo", type=Path, default=Path("."))
        p.add_argument("--template", type=Path)
        if mode == "render":
            p.add_argument("--output-dir", type=Path)
    skill = modes.add_parser("install-skill", help="個人用の手順を新規登録")
    skill.add_argument("host", choices=HOSTS)


def agent_command(args):
    if args.mode == "install-skill":
        return install(args.host)
    if args.mode == "prepare":
        return exchange(args.repo, args.template)
    return exchange(
        args.repo,
        args.template,
        reply=decode(sys.stdin.read(LIMIT + 1)),
        output=args.output_dir,
    )
