import csv


def write_elliptic(root):
    root.mkdir()
    with (root / "elliptic_txs_features.csv").open("w", newline="", encoding="utf-8") as features, (
        root / "elliptic_txs_classes.csv"
    ).open("w", newline="", encoding="utf-8") as classes:
        feature_rows, class_rows = csv.writer(features), csv.writer(classes)
        class_rows.writerow(["txId", "class"])
        for step in (1, 2, 3, 29, 30, 34, 35, 42, 43, 49):
            for index, label in enumerate(("2", "1", "unknown")):
                tx_id = 230_000_000 + step * 10 + index
                feature_rows.writerow([tx_id, step, step + index, index, *([4] * 163)])
                class_rows.writerow([tx_id, "2" if step == 49 and label == "unknown" else label])
    with (root / "elliptic_txs_edgelist.csv").open("w", newline="", encoding="utf-8") as stream:
        rows = csv.writer(stream)
        rows.writerow(["txId1", "txId2"])
        for step in (1, 2, 3, 29, 30, 34, 35, 42, 43, 49):
            tx_id = 230_000_000 + step * 10
            rows.writerow([tx_id, tx_id + 1])
        rows.writerows([(230_000_020, 230_000_010), (230_000_020, 230_000_030),
                        (230_000_350, 230_000_340), (230_000_430, 230_000_350)])
    return root
