# Chip Harbor Benchmark Template

面向芯片设计（数字 RTL 与模拟 / 混合信号集成电路）的通用 **Harbor** 任务格式模版，采用模型工作区（`environment/`）、参考实现（`solution/`）与独立离线判分容器（`tests/`）物理隔离结构。

## 目录结构

```text
tasks/<task-id>/
├── task.toml                  # Harbor 任务配置（separate 独立判分容器、no-network 断网运行）
├── instruction.md             # 任务入口说明与交付约定
├── environment/               # 模型可见工作区
│   ├── ...                    # 数字题挂载至 /work（NDF 0.2 spec/ + public/ + rtl/filelist.f）
│   └── ...                    # 模拟题构建至 /app（Dockerfile + starter/{circuit.*,spec/,signoff/,testbench/}）
├── solution/                  # 参考解（solve.sh + rtl/ 或 circuit.{spi,sim}）
└── tests/                     # 独立密封判分目录（test.sh + 形式化/仿真/PPA 或 PVT/SOA 电学签核）
```

## 示例任务（`tasks/`）

### 数字 RTL

| 任务目录 | 简介 |
| --- | --- |
| [`qdi-dualrail-wormhole-switch-4x4`](tasks/qdi-dualrail-wormhole-switch-4x4/) | 四相归零 `1-of-2` 双轨 `4x4` 虫孔交换矩阵（`async_xray` 结构审计 + 形式化 + 仿真 + SKY130HD PPA） |
| [`async-2phase-handshake-bridge`](tasks/async-2phase-handshake-bridge/) | 三时钟域 `2-Phase NRZ / 4-Phase RZ` 双向握手协议转换桥（`cdc-verify` + 形式化 + 仿真 + SKY130HD PPA） |
| [`axi4-async-burst-bridge`](tasks/axi4-async-burst-bridge/) | 三时钟域 AXI4 全五通道突发事务与静默排空桥（`cdc-verify` + 形式化 + 仿真 + SKY130HD PPA） |

### 模拟 / 混合信号电路

| 任务目录 | 简介 |
| --- | --- |
| [`gf180-tps7a47-ultralownoise-rf-ldo-pvt-xyce`](tasks/gf180-tps7a47-ultralownoise-rf-ldo-pvt-xyce/) | GF180MCU `3.30 V / 100 mA` 超低噪声 RF LDO（Xyce 全 PVT + `.op`/`.ac`/`.noise` SOA 签核） |
| [`ihp-sg13g2-ref70-ultralownoise-hbt-vref-pvt-vacask`](tasks/ihp-sg13g2-ref70-ultralownoise-hbt-vref-pvt-vacask/) | IHP SG13G2 `1.250 V` 曲率补偿 SiGe HBT 带隙基准源（VACASK 全 PVT + HBT/MOS SOA 签核） |
| [`ihp-sg13g2-ctle-28g-nrz-tunable-ac-termination-pvt`](tasks/ihp-sg13g2-ctle-28g-nrz-tunable-ac-termination-pvt/) | IHP SG13G2 `3.3 V 28 Gb/s` NRZ 全差分可调谐 CTLE（ngspice 50 Ω 阻抗匹配 + 全 PVT 签核） |
| [`sky130-fd-opamp-cmfb-pvt`](tasks/sky130-fd-opamp-cmfb-pvt/) | Sky130 连续时间共模反馈（CMFB）全差分运放（ngspice 全 PVT 与失配 24 项指标签核） |

## 快速使用

```bash
# 1. 静态校验全部任务（数字 RTL + 模拟 IC 结构、隔离规则、无二进制与规范一致性）
python3 scripts/validate_tasks.py

# 2. 数字 RTL 任务：构建多架构 (x86_64 / aarch64) 离线 EDA 镜像或本地运行 NOP + Oracle 闭环
docker build -t async-rtl-bench/eda-env:latest docker/
#    若宿主机本地直接运行判分，需安装开源工具链与 cdc-verify：
#    cargo install --git https://github.com/Peiki0622/cdc_verifier.git --locked
python3 scripts/validate_tasks.py --task async-2phase-handshake-bridge --run-verifier

# 3. 模拟 IC 任务：使用 Harbor 运行（自动拉取各题 digest 锁定的公开仿真镜像）
harbor run --agent oracle --path tasks/gf180-tps7a47-ultralownoise-rf-ldo-pvt-xyce
harbor run --agent nop    --path tasks/gf180-tps7a47-ultralownoise-rf-ldo-pvt-xyce
```

## 开发与质检文档

- 数字 RTL 任务规范与判分指南：[`docs/AUTHORING_GUIDE.md`](docs/AUTHORING_GUIDE.md)
- 模拟电路任务质量标准、常见陷阱与质检 Prompt：[`docs/analog/TASK_QUALITY_STANDARD.md`](docs/analog/TASK_QUALITY_STANDARD.md)、[`docs/analog/TASK_PITFALLS_GUIDE.md`](docs/analog/TASK_PITFALLS_GUIDE.md)、[`docs/analog/TASK_QC_PROMPT.md`](docs/analog/TASK_QC_PROMPT.md)
