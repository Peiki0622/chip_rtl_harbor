# Public reproducible multi-arch (x86_64 & aarch64) EDA runtime image for Chip / RTL Harbor 1.4 tasks
# Build command:
#   docker build -t async-rtl-bench/eda-env:latest docker/
#
# Bundles (all version/commit-pinned, built natively for target arch, fail-fast verified):
#   - Yosys, SymbiYosys (sby), Bitwuzla, Z3, Verilator, Icarus Verilog (iverilog/vvp) via OSS CAD Suite 2025-02-10
#   - OpenROAD 26Q1 (with integrated OpenSTA), built from pinned upstream source commit
#   - Open-source `cdc-verify` (https://github.com/Peiki0622/cdc_verifier, MIT/Apache-2.0), built from pinned source commit
#   - SkyWater SKY130HD standard-cell library (tt_025C_1v80.lib + tech/cell LEFs) via Volare
#   - Non-root `solver` user (UID 1000) and Harbor `/work`, `/tests`, & `/logs/verifier` layout

ARG BASE_IMAGE=ubuntu:24.04
ARG OPENROAD_TAG=26Q1
ARG OPENROAD_COMMIT=66f3c05015566aa40e7f06334bc41c56d7efb635
ARG CDC_VERIFIER_COMMIT=0bbcf5a97f46c2e0a88daedf0764e8fd33a6d5fd
ARG RUST_TOOLCHAIN=1.94.0
ARG OSS_CAD_DATE=2025-02-10
ARG OSS_CAD_TAG=20250210
ARG SKY130_COMMIT=0fe599b2afb6708d281543108caf8310912f54af

# ------------------------------------------------------------------------------
# Stage 1: OpenROAD system & library dependencies (x86_64 & aarch64)
# ------------------------------------------------------------------------------
FROM ${BASE_IMAGE} AS openroad-deps

ARG DEBIAN_FRONTEND=noninteractive
ARG OPENROAD_COMMIT
ENV LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    TZ=UTC

SHELL ["/bin/bash", "-euo", "pipefail", "-c"]

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl git \
    && curl -fsSL "https://raw.githubusercontent.com/The-OpenROAD-Project/OpenROAD/${OPENROAD_COMMIT}/etc/DependencyInstaller.sh" \
        -o /tmp/DependencyInstaller.sh \
    && chmod +x /tmp/DependencyInstaller.sh \
    && /tmp/DependencyInstaller.sh -base \
    && /tmp/DependencyInstaller.sh -common -save-deps-prefixes=/etc/openroad_deps_prefixes.txt \
    && printf '%s\n' /opt/or-tools/lib /usr/local/lib > /etc/ld.so.conf.d/openroad.conf \
    && ldconfig \
    && rm -rf /tmp/DependencyInstaller* /var/lib/apt/lists/*

# ------------------------------------------------------------------------------
# Stage 2: Build OpenROAD (with integrated OpenSTA) from pinned upstream commit
# ------------------------------------------------------------------------------
FROM openroad-deps AS openroad-builder

ARG OPENROAD_TAG
ARG OPENROAD_COMMIT
ENV PATH="/usr/local/bin:${PATH}"

RUN git clone --depth 1 --branch "${OPENROAD_TAG}" --recurse-submodules --shallow-submodules \
        https://github.com/The-OpenROAD-Project/OpenROAD.git /OpenROAD \
    && test "$(git -C /OpenROAD rev-parse HEAD)" = "${OPENROAD_COMMIT}" \
    && mapfile -t DEPS_CMAKE_ARGS < <(xargs -n1 printf '%s\n' < /etc/openroad_deps_prefixes.txt) \
    && cmake -B /OpenROAD/build -S /OpenROAD \
        -DCMAKE_BUILD_TYPE=Release \
        -DBUILD_GUI=OFF \
        -DBUILD_PYTHON=OFF \
        -DENABLE_TESTS=OFF \
        -DOPENROAD_VERSION="${OPENROAD_TAG}" \
        "${DEPS_CMAKE_ARGS[@]}" \
    && cmake --build /OpenROAD/build --target openroad -j "$(nproc)" \
    && test -x /OpenROAD/build/bin/openroad \
    && /OpenROAD/build/bin/openroad -version

# ------------------------------------------------------------------------------
# Stage 3: Build open-source `cdc-verify` natively for target arch
# ------------------------------------------------------------------------------
FROM ${BASE_IMAGE} AS cdc-builder

ARG DEBIAN_FRONTEND=noninteractive
ARG RUST_TOOLCHAIN
ARG CDC_VERIFIER_COMMIT

SHELL ["/bin/bash", "-euo", "pipefail", "-c"]

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential ca-certificates curl git \
    && rm -rf /var/lib/apt/lists/* \
    && ARCH="$(uname -m)" \
    && case "${ARCH}" in \
         x86_64)  RUST_HOST="x86_64-unknown-linux-gnu" ;; \
         aarch64) RUST_HOST="aarch64-unknown-linux-gnu" ;; \
         *) echo "Unsupported architecture: ${ARCH}" >&2; exit 1 ;; \
       esac \
    && curl -fsSL "https://static.rust-lang.org/rustup/dist/${RUST_HOST}/rustup-init" -o /tmp/rustup-init \
    && chmod +x /tmp/rustup-init \
    && /tmp/rustup-init -y --no-modify-path --profile minimal --default-toolchain "${RUST_TOOLCHAIN}" \
    && rm -f /tmp/rustup-init \
    && git clone https://github.com/Peiki0622/cdc_verifier.git /src/cdc_verifier \
    && git -C /src/cdc_verifier checkout --detach "${CDC_VERIFIER_COMMIT}" \
    && test "$(git -C /src/cdc_verifier rev-parse HEAD)" = "${CDC_VERIFIER_COMMIT}" \
    && /root/.cargo/bin/cargo build --release --locked \
        --manifest-path /src/cdc_verifier/Cargo.toml --bin cdc-verify \
    && test -x /src/cdc_verifier/target/release/cdc-verify \
    && /src/cdc_verifier/target/release/cdc-verify --version

# ------------------------------------------------------------------------------
# Stage 4: Final Harbor 1.4 EDA runtime image
# ------------------------------------------------------------------------------
FROM openroad-deps AS runtime

ARG DEBIAN_FRONTEND=noninteractive
ARG OSS_CAD_DATE
ARG OSS_CAD_TAG
ARG SKY130_COMMIT

SHELL ["/bin/bash", "-euo", "pipefail", "-c"]

RUN apt-get update && apt-get install -y --no-install-recommends \
        bash build-essential bzip2 ca-certificates curl diffutils file g++ git \
        jq less make patch perl python3 python3-venv ripgrep \
        tcl unzip xz-utils zstd \
    && rm -rf /var/lib/apt/lists/*

# 1. Install YosysHQ OSS CAD Suite (yosys, sby, bitwuzla, z3, verilator, iverilog, vvp)
RUN ARCH="$(uname -m)" \
    && case "${ARCH}" in \
         x86_64)  OSS_ARCH="linux-x64" ;; \
         aarch64) OSS_ARCH="linux-arm64" ;; \
         *) echo "Unsupported architecture: ${ARCH}" >&2; exit 1 ;; \
       esac \
    && curl -fsSL "https://github.com/YosysHQ/oss-cad-suite-build/releases/download/${OSS_CAD_DATE}/oss-cad-suite-${OSS_ARCH}-${OSS_CAD_TAG}.tgz" \
       | tar -xz -C /opt

# 2. Install SKY130HD PDK via Volare into /opt/pdks (auto-discovered by tests/trusted/ppa)
RUN python3 -m venv /opt/volare-venv \
    && /opt/volare-venv/bin/pip install --no-cache-dir volare \
    && mkdir -p /opt/pdks \
    && /opt/volare-venv/bin/volare enable --pdk-root /opt/pdks --pdk sky130 "${SKY130_COMMIT}" \
    && rm -rf /opt/volare-venv

# 3. Copy compiled OpenROAD and open-source `cdc-verify` binaries
RUN mkdir -p /opt/openroad/bin
COPY --from=openroad-builder /OpenROAD/build/bin/openroad /opt/openroad/bin/openroad
COPY --from=cdc-builder /src/cdc_verifier/target/release/cdc-verify /usr/local/bin/cdc-verify

ENV PATH="/opt/openroad/bin:/opt/oss-cad-suite/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
RUN printf '%s\n' \
    'export PATH=/opt/openroad/bin:/opt/oss-cad-suite/bin:$PATH' \
    > /etc/profile.d/00-async-eda-path.sh \
    && chmod 0644 /etc/profile.d/00-async-eda-path.sh

# 4. Fail-fast smoke gate: verify every EDA binary executes and SKY130HD views exist
RUN openroad -version \
    && cdc-verify --version \
    && yosys -V >/dev/null \
    && sby --version >/dev/null \
    && bitwuzla --version >/dev/null \
    && verilator --version >/dev/null \
    && iverilog -V >/dev/null \
    && vvp -V >/dev/null \
    && test -f /opt/pdks/sky130A/libs.ref/sky130_fd_sc_hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib \
    && test -f /opt/pdks/sky130A/libs.ref/sky130_fd_sc_hd/techlef/sky130_fd_sc_hd__nom.tlef \
    && test -f /opt/pdks/sky130A/libs.ref/sky130_fd_sc_hd/lef/sky130_fd_sc_hd.lef

# 5. Create non-root `solver` user (UID 1000) required by Harbor 1.4 healthcheck
RUN if id -u 1000 >/dev/null 2>&1; then \
        EXISTING_USER="$(id -nu 1000)" \
        && userdel -r "${EXISTING_USER}"; \
    fi \
    && useradd -m -u 1000 -s /bin/bash solver \
    && mkdir -p /work /tests /logs/verifier /logs/artifacts \
    && chown -R solver:solver /work /logs

USER solver
WORKDIR /work
CMD ["/bin/bash"]
