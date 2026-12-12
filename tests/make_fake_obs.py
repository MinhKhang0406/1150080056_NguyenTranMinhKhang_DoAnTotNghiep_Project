"""
SINH cache_lst.csv / cache_feat.csv / sampling_frame.csv GIẢ (đúng tên cột mà 07 đọc) từ các tập train/val/test của make_fake_data.py
=====================================================================================================================================
Nhóm script 17-21 lấy quan sát theo ngày qua hàm load_observations của 07, vốn đọc 3 file của 04. Script này dựng 3 file đó từ dữ liệu giả
(mỗi cặp (date_t, point_id) một dòng, LST_t làm LST_C) để thử luồng mà không cần GEE. Số liệu KHÔNG có ý nghĩa khoa học.

    python ../tests/make_fake_data.py --out ../data_fake
    python ../tests/make_fake_obs.py  --data_dir ../data_fake
"""
import argparse
import os

import numpy as np
import pandas as pd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data_dir", default="../data_fake")
    ap.add_argument("--seed", type=int, default=3)
    args = ap.parse_args()
    rng = np.random.default_rng(args.seed)
    parts = []
    for fn in ("train.csv", "val.csv", "test_temporal.csv", "test_spatial.csv"):
        p = os.path.join(args.data_dir, fn)
        if os.path.exists(p) and os.path.getsize(p):
            parts.append(pd.read_csv(p))
    raw = pd.concat(parts, ignore_index=True)
    obs = raw.drop_duplicates(["date_t", "point_id"]).reset_index(drop=True)
    # lấy thêm LST ở ngày nhãn cho các ngày chưa có dòng 't' riêng (ngày cuối chuỗi)
    tgt = raw.drop_duplicates(["date_target", "point_id"])[["date_target", "point_id", "LST_target"]]
    tgt = tgt.rename(columns={"date_target": "date_t", "LST_target": "LST_t"})
    extra = tgt.merge(obs[["date_t", "point_id"]], on=["date_t", "point_id"], how="left", indicator=True)
    extra = extra[extra["_merge"] == "left_only"].drop(columns="_merge")
    lst = pd.concat([obs[["date_t", "point_id", "LST_t"]], extra], ignore_index=True)

    lst_out = pd.DataFrame({"date": lst["date_t"], "point_id": lst["point_id"], "LST_C": lst["LST_t"].round(3),
                            "ST_UNC_K": rng.uniform(0.5, 2.9, len(lst)).round(2)})
    feat = obs[["date_t", "point_id", "NDVI", "NDBI", "NDWI", "Temp_2m", "Precip", "Humidity", "Wind", "Solar"]].rename(columns={"date_t": "date"})
    pts = raw.drop_duplicates("point_id")[["point_id", "lon", "lat", "ADM1_NAME", "ADM2_NAME", "district_area_km2"]].copy()
    names = sorted(pts["ADM2_NAME"].unique())
    pts["district_idx"] = pts["ADM2_NAME"].map({n: i for i, n in enumerate(names)})
    pts = pts[["point_id", "lon", "lat", "district_idx", "ADM1_NAME", "ADM2_NAME", "district_area_km2"]]

    lst_out.to_csv(os.path.join(args.data_dir, "cache_lst.csv"), index=False)
    feat.to_csv(os.path.join(args.data_dir, "cache_feat.csv"), index=False)
    pts.to_csv(os.path.join(args.data_dir, "sampling_frame.csv"), index=False)
    print(f"✅ cache_lst.csv ({len(lst_out):,} dòng, {lst_out['date'].nunique()} ngày), cache_feat.csv ({len(feat):,}), "
          f"sampling_frame.csv ({len(pts)} điểm / {pts['district_idx'].nunique()} đơn vị) -> {args.data_dir}")


if __name__ == "__main__":
    main()
