#!/usr/bin/env python3
"""生成轻量 SBOM 与依赖许可证清单，不访问网络。"""
import importlib.metadata
import json
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) != 3:
        raise SystemExit("用法：python3 scripts/sbom.py requirements.txt 输出目录")
    requirements = Path(sys.argv[1])
    output = Path(sys.argv[2])
    output.mkdir(parents=True, exist_ok=True)
    packages = []
    for line in requirements.read_text("utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, _, version = line.partition("==")
        try:
            distribution = importlib.metadata.distribution(name)
            installed = distribution.version
            license_name = distribution.metadata.get("License") or "未声明"
        except importlib.metadata.PackageNotFoundError:
            installed, license_name = "未安装", "未核验"
        packages.append({"name": name, "required": version, "installed": installed,
                         "license": license_name})
    (output / "sbom.json").write_text(json.dumps({
        "bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
        "components": [{"type": "library", "name": item["name"], "version": item["required"],
                        "properties": [{"name": "installed_version", "value": item["installed"]},
                                       {"name": "license", "value": item["license"]}]} for item in packages],
    }, ensure_ascii=False, indent=2), "utf-8")
    lines = ["# 依赖与许可证清单", "", "| 依赖 | 锁定版本 | 当前环境 | 许可证 |", "|---|---|---|---|"]
    lines += [f"| {item['name']} | {item['required']} | {item['installed']} | {item['license']} |"
              for item in packages]
    (output / "LICENSES.md").write_text("\n".join(lines) + "\n", "utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
