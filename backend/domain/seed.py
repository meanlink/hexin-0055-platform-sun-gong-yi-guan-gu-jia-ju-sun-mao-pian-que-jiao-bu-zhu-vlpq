def seed(conn):
    with conn.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO joinery_benches (code,gallery) VALUES (%s,%s) ON CONFLICT (code) DO NOTHING""",
            [("BENCH-N01", "Furniture teaching gallery"), ("BENCH-S04", "Secondary demonstration bay")],
        )
        cursor.executemany(
            """INSERT INTO joint_positions (code,bench_code,display_section,gap_limit_mm)
               VALUES (%s,%s,%s,%s) ON CONFLICT (code) DO NOTHING""",
            [("JOINT-D06", "BENCH-N01", "North mock cabinet lintel", 0.22),
             ("JOINT-D07", "BENCH-N01", "North second mock cabinet rail", 0.22)],
        )
        cursor.executemany(
            """INSERT INTO trial_inserts (code,bench_code,profile,angle_deg,pad_mm)
               VALUES (%s,%s,%s,%s,%s) ON CONFLICT (code) DO NOTHING""", [
                ("PATCH-A01", "BENCH-N01", "tip", 45.3, 1.08),
                ("PATCH-A02", "BENCH-N01", "tip", 45.5, 1.0),
                ("PATCH-OFF", "BENCH-N01", "tip", 46.2, 1.0),
                ("PATCH-B01", "BENCH-S04", "tip", 45.2, 1.1),
            ],
        )
        cursor.execute(
            """INSERT INTO gauge_batches (code,status,label,shift_no,note)
               VALUES ('BATCH-BASE','active','初始在用量规批','BASE',
                       '环境快照自带的九件已分类量规，作为换档重送前的在用批')
               ON CONFLICT (code) DO NOTHING""",
        )
        gauges = [
            ("tip", 44.8, 0.92, 1.5), ("tip", 45.5, 1.15, 1.7), ("tip", 45.0, 1.03, 1.8),
            ("heel", 67.0, 2.88, 4.5), ("heel", 65.4, 3.11, 4.8), ("heel", 66.1, 3.2, 4.0),
            ("bridge", 89.1, 5.91, 7.5), ("bridge", 91.1, 6.2, 8.1), ("bridge", 90.2, 6.07, 8.4),
        ]
        cursor.executemany(
            """INSERT INTO corner_gauges (ref,profile,angle_deg,gap_mm,loss_mm,batch_code)
               VALUES (%s,%s,%s,%s,%s,'BATCH-BASE') ON CONFLICT (ref) DO NOTHING""",
            [(f"GAGE-{index:02d}", *shape) for index, shape in enumerate(gauges, 1)],
        )
        cursor.execute(
            """UPDATE gauge_batches b
               SET gauge_count=(SELECT count(*) FROM corner_gauges g WHERE g.batch_code=b.code)
               WHERE b.code='BATCH-BASE'""",
        )
