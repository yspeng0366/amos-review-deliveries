"""Lane I landing-manual integrity check: referenced files, sections, no secrets."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
SECTIONS = ["落地门禁", "隔离演练", "身份发放", "冒烟验收", "回滚决策树", "数据恢复"]
SECRET = re.compile(r"(sk-[A-Za-z0-9]{16,}|-----BEGIN|AKIA[0-9A-Z]{16})")


def check() -> list[str]:
    manual = (ROOT / "lane-i/LANDING_MANUAL.md").read_text()
    problems = []
    for ref in sorted(set(re.findall(r"`((?:parallel|lane-c)/[\w./-]+)`", manual))):
        if not (ROOT / ref).exists():
            problems.append(f"missing ref {ref}")
    for sec in SECTIONS:
        if sec not in manual:
            problems.append(f"missing section {sec}")
    if SECRET.search(manual):
        problems.append("secret-like string found")
    # I-R2-1/2/3 regression: stale C2 pending phrases, overstated opening, CI labeling
    stale = ["C2 收尾中", "进行中，未验收（C2-I1-R5）", "C2 复审、Gateway、Cue Adapter 均未就绪",
             "工程件基本齐了，落地只剩三道门"]
    for doc in ["lane-i/LANDING_MANUAL.md", "parallel/identity-handoff.md",
                "parallel/security-matrix.md", "parallel/e2e-plan.md"]:
        text = (ROOT / doc).read_text()
        for phrase in stale:
            if phrase in text:
                problems.append(f"stale phrase in {doc}: {phrase}")
    if "reviewer-unverified" not in manual:
        problems.append("CI evidence not labeled reviewer-unverified")
    if "技术验收项仍未闭合" not in manual:
        problems.append("opening understates remaining technical work")
    return problems


if __name__ == "__main__":
    issues = check()
    print("\n".join(issues) if issues else "manual check PASS")
    raise SystemExit(1 if issues else 0)
