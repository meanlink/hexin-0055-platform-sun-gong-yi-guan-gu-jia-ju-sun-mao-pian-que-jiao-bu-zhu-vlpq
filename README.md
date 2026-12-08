# 台榫 · 工艺馆古家具榫卯片缺角补装

河坪工艺馆的五名讲解员用仿制榫片练习缺角识别和原位复装。不同台的量规和预制片过去混放，手工按角度和角损排查耗时，复装不妥时也难找回原量测。后端用带特征权重的 k 近邻诊断缺角类别，按本台备用片的角度与缝隙筛候选，并保留另一位复核员的坐实读数。合成数据只服务展示教具。

## 启动

```sh
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl -fsS http://127.0.0.1:18484/health
curl -fsS http://127.0.0.1:18484/openapi.json
```

网关、FastAPI、PostgreSQL 为 18484、19484、17984。Worker 后台计算，Redis 提供心跳。重复 seed 保留处置历史。宿主开发配置 DATABASE_URL、REDIS_URL、JWT_SECRET 和 PROJECT_ID 后，在 backend 启动 uvicorn main:app 与 python -m core.queue_worker。环境文件管理端口、口令、JWT 和演示开关。领域代码在 backend/domain，约束在 backend/migrations，许可见 LICENSE。

| 账号 | 演示密码 | 职责 |
|---|---|---|
| admin | admin-hexin-demo | 管实物和量规，独立复装复核 |
| operator | operator-hexin-demo | 录榫角、算候选和放入试装 |
| viewer | viewer-hexin-demo | 查台位、诊断和记录 |

用 POST /auth/login 取得 Bearer 凭证。账号枚举见 core/access.py 与迁移 001。几何类型见 benches.py 与迁移 010、020。复装状态见 trials.py 与迁移 030。

## 展示剧本

1. 10:00 从 GET /benches/BENCH-N01 查原台三片备品。GET /gauges 显示九份已分类量规。
2. 10:08 以 POST /cases 登记 ref、joint_code、angle_deg、gap_mm 与 loss_mm。JOINT-D06 的读数为 45.2°、1.08 mm 和 1.68 mm。
3. 10:10 以 POST /cases/{ref}/diagnosis 排模型，GET /jobs/{id} 查分类为 tip。台上角差和厚度差符合条件的只有 PATCH-A01、PATCH-A02。
4. 10:20 对 POST /cases/{ref}/trials 填 trial_ref 和 insert_code。另一教学台上 PATCH-B01 尺寸虽近，跨台领片拒绝。原台合格片进入独占试装。
5. 10:30 复核员对 POST /trials/{ref}/reinstall 填 seated、residual_gap_mm 和 note。首片实查余缝 0.29 mm，大于位置限值 0.22 mm，退回原台。
6. 10:45 更换 PATCH-A02，余缝 0.12 mm 且坐实，由管理员复装入位。教具占用此片，不能再次领取。GET /cases/{ref} 保留先退后入的两次记录。

## 嵌入特征

按实际角、缺缝、角损得到加权欧氏距离。三个尺度为 15°、4 mm、8 mm，对应权 2.4、3.0、1.5。最近三个按倒数距离投票，报告保留邻居、置信度和参考输入摘要。取同一工位、同分类下角差不大于 0.8°、垫片差不大于 0.25 mm 的实物。诊断只给候选，复装仍逐片做余缝和坐实判定。
