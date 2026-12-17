# -*- coding: utf-8 -*-
"""遥感筛查离线执行入口：检索最近场景、下载 AOI 瓦片、写缓存。

演示机禁止由网页请求触发下载（teamkit/03 合同），本工具在有外网的机器上手动运行：
    python -B backend/tools/remote_sensing/run.py --pad 500
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

import remote_sensing as rs  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default=str(ROOT / "teamkit" / "shared" / "site.json"))
    ap.add_argument("--pad", type=int, default=500, help="场地外扩米数（决定下载范围）")
    ap.add_argument("--days", type=int, default=90, help="向前检索天数")
    ap.add_argument("--max-cloud", type=float, default=30, help="云量上限 %%")
    ap.add_argument("--scene", default="", help="指定场景 ID（如 S2B_49TCE_20261211），跳过候选循环")
    ap.add_argument("--no-overview", action="store_true", help="跳过概览图")
    args = ap.parse_args()
    site = json.loads(Path(args.site).read_text(encoding="utf-8-sig"))
    print("开始处理：检索候选 → AOI 覆盖校验 → 下载瓦片 → NDVI 统计", flush=True)
    result = rs.run_pipeline(site, pad_m=args.pad, overview=not args.no_overview,
                             scene_id=args.scene or None)
    print(json.dumps({k: result[k] for k in ("sceneId", "datetime", "cloudCover", "attribution")},
                     ensure_ascii=False, indent=1))
    for a in result["arrays"]:
        print(f"  {a['arrayId']}: ndvi={a['ndvi']} frac={a['validFraction']} "
              f"{'复核:' + a['reason'] if a['review'] else ''}")
    print("缓存：", rs.CACHE_FILE)


if __name__ == "__main__":
    main()
