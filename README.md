# Chip RTL Harbor Template

面向芯片 / RTL 设计与验证任务的通用 **Harbor `1.4`** 任务格式模版（采用模块化 **NDF `0.2`** 黑盒规范与双容器离线隔离判分）。

## 目录结构

每个任务位于 `tasks/<task-id>/`，严格分离模型可见工作区（`environment/`）、参考实现（`solution/`）与独立判分器（`tests/`）：

```text
tasks/<task-id>/
├── task.toml                  # Harbor 1.4 配置（separate 独立判分容器、no-network 断网运行）
├── instruction.md             # 任务入口说明与交付/计分约定
├── environment/               # 模型可见目录（挂载为 /work，不放 Dockerfile 或测试台）
│   ├── ndf.yaml / ndf.lock
│   ├── public/                # 顶层端口声明 interface.sv 与元数据 interface.json（只读）
│   ├── spec/                  # NDF 0.2 黑盒规范：intent.md / timing.md / functions.md / constraints.md
│   └── rtl/filelist.f         # 候选 RTL 提交目录与编译清单
├── solution/                  # 参考解（solve.sh + rtl/）
└── tests/                     # 独立判分目录（挂载为 /tests）
    ├── test.sh                # Harbor 判分入口（输出 /logs/verifier/reward.txt 与 grade_report.json）
    ├── Makefile               # 判分阶段编排（env -> check -> cdc/async_xray -> formal -> sim_xz -> sim_verilator -> ppa -> score）
    └── trusted/               # 密封接口真值、静态/CDC/形式化检查、仿真测试台与 SKY130HD PPA 计分脚本
```

## 示例任务（`tasks/`）

| 任务目录 | 简介 |
| --- | --- |
| [`qdi-dualrail-wormhole-switch-4x4`](tasks/qdi-dualrail-wormhole-switch-4x4/) | 四相归零 `1-of-2` 双轨 `4x4` 虫孔交换矩阵（`async_xray` 结构审计 + 形式化 + 仿真 + PPA） |
| [`async-2phase-handshake-bridge`](tasks/async-2phase-handshake-bridge/) | 三时钟域 `2-Phase NRZ / 4-Phase RZ` 双向握手协议转换桥（`cdc-verify` + 形式化 + 仿真 + PPA） |
| [`axi4-async-burst-bridge`](tasks/axi4-async-burst-bridge/) | 三时钟域 AXI4 全五通道突发事务与静默排空桥（`cdc-verify` + 形式化 + 仿真 + PPA） |

## 快速使用

```bash
# 1. 构建离线多架构 (x86_64 / aarch64) EDA 运行镜像
#    （内置版本锁定的 OSS CAD Suite、OpenROAD 26Q1、SKY130HD PDK 与开源 cdc-verify）
docker build -t async-rtl-bench/eda-env:latest docker/

#    若直接在宿主机本地运行判分（不经 Docker），请确保 PATH 中包含上述开源 EDA 工具与 cdc-verify：
#    cargo install --git https://github.com/Peiki0622/cdc_verifier.git --locked

# 2. 校验任务包结构、NDF 规范与计分配置
python3 scripts/validate_tasks.py

# 3. 运行单题端到端 NOP (0.0) + Oracle (0.72) 判分闭环（限制 <= 3 核）
python3 scripts/validate_tasks.py --task async-2phase-handshake-bridge --run-verifier
```

详细规范编写与判分器约定见 [`docs/AUTHORING_GUIDE.md`](docs/AUTHORING_GUIDE.md)。
