"""Pin check: tags are refused, commit SHAs and digests pass."""

from supplychain import pins

SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"
DIGEST = "sha256:" + "a" * 64


def test_actions():
    assert pins.check_action(f"actions/checkout@{SHA}") is None
    assert pins.check_action("./.github/actions/local") is None
    assert pins.check_action("actions/checkout@v4")
    assert pins.check_action("actions/checkout@main")
    assert pins.check_action("actions/checkout@3d3c42e")  # short SHAs are ambiguous
    assert pins.check_action("actions/checkout")
    assert pins.check_action(f"org/repo/.github/workflows/x.yml@{SHA}") is None
    assert pins.check_action("docker://alpine:3.20")
    assert pins.check_action(f"docker://alpine@{DIGEST}") is None


def test_images():
    assert pins.check_image(f"postgres:16@{DIGEST}") is None
    assert pins.check_image("postgres:16")
    assert pins.check_image("postgres")
    assert pins.check_image("scratch") is None


def test_dockerfile_args_and_stages(tmp_path):
    (tmp_path / "Dockerfile").write_text(
        f"ARG BASE=python:3.12-slim@{DIGEST}\n"
        "FROM ${BASE} AS build\n"
        "FROM build\n"
        "FROM --platform=linux/amd64 debian:12\n"
    )
    found = pins.scan_repo(tmp_path)
    assert [(f.line, f.ref) for f in found] == [(4, "debian:12")]


def test_workflow_and_compose_scan(tmp_path):
    wf = tmp_path / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "ci.yml").write_text(
        f"jobs:\n  a:\n    steps:\n      - uses: actions/checkout@{SHA}  # v7.0.1\n"
        "      - uses: 'actions/setup-python@v5'\n"
        "    services:\n      db:\n        image: postgres:16\n"
    )
    (tmp_path / "compose.yaml").write_text(f"services:\n  db:\n    image: postgres@{DIGEST}\n")
    found = pins.scan_repo(tmp_path)
    assert [(f.path, f.line) for f in found] == [
        (".github/workflows/ci.yml", 5),
        (".github/workflows/ci.yml", 8),
    ]
