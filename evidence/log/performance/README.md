# 历史性能复核

256 KiB 原始目录 ~/proj63-vm-stage1/dot-page-clock-health-eu-setup-budget-runner-1211/clock-health-eu-hwait-setup-budget-01。原指标和哈希来自 ~/proj63-checkpoints/dot-takeover-1210/contest-release-draft/SCOPED_P99_EXTERNAL_EVIDENCE_20261211。warm256/raw/plan.json 保存顺序和配置。十二份串口和原 plan、summary 逐份核对历史 SHA256。各靴 128 正例取排序第 127 位为 P99，最后计算六对 U/E 中位数。此次为历史串口复算。

集成后在仓库根执行：

    python3 tests/performance/replay-warm256.py
    bash tests/performance/replay-placement.sh
    (cd evidence/proj63/2026-12-07-phase3-four-mode && sha256sum -c SHA256SUMS)

Phase3 缺失日志来自 ~/proj63-checkpoints/dot-takeover-1210/phase3-four-mode-recovery，完整组合清单实测输出见 phase3-verification.log。SQLite 八靴来自 ~/proj63-vm-stage1/rq-sqlite-bg-affinity-1210/block-*-on-affinity。额外 BG=2 对照回放见 ../negative/sqlite-replay.log。
