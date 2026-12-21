# The upstream runtime provides ARGoS, the unmodified robot controllers and web plugin.
ARG LSMART_BASE=lunjohnzhang/lsmart@sha256:4dad94f9f9be52d22820be540dfaf0c74f07f5c8232e684fc03f8bc78f974657
FROM ${LSMART_BASE} AS compiler
USER root
ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential cmake ca-certificates libboost-filesystem-dev \
    libboost-program-options-dev libboost-system-dev libspdlog-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /build/lsmart
COPY --from=upstream /lsmart.tar.gz /build/lsmart.tar.gz
RUN echo '5178b44ac6674b3f65e9f564af9186a0c0fabb1890e0ce38320b55682cb0792e  /build/lsmart.tar.gz' | sha256sum -c - \
    && tar -xzf /build/lsmart.tar.gz --strip-components=1
RUN cmake -S client/externalDependencies/rpclib -B /build/rpc -DCMAKE_BUILD_TYPE=Release \
    && cmake --build /build/rpc --parallel 4 && cmake --install /build/rpc
COPY patch.py *.h *.cpp /build/integration/
COPY tests/dispatch.cpp /build/integration/tests/dispatch.cpp
RUN c++ -std=c++17 /build/integration/tests/dispatch.cpp -o /build/dispatch-test \
    && /build/dispatch-test \
    && python3 /build/integration/patch.py . \
    && cmake -S server -B /build/server -DCMAKE_BUILD_TYPE=Release \
    && cmake --build /build/server --parallel 4 \
    && cmake -S planner/RHCR -B /build/rhcr -DCMAKE_BUILD_TYPE=Release \
    && cmake --build /build/rhcr --parallel 4

FROM ${LSMART_BASE}
USER root
COPY --from=compiler /build/server/ExecutionManager /usr/project/server/build/ExecutionManager
COPY --from=compiler /build/rhcr/lifelong /usr/project/planner/RHCR/build/lifelong
COPY --from=compiler /build/lsmart/run_lifelong.py /usr/project/run_lifelong.py
COPY --from=compiler /build/lsmart/ArgosConfig /usr/project/ArgosConfig
COPY launch.py /usr/project/dynamic.py
LABEL net.lsmart.dynamic.revision="affaa43db4faf2595e2126fe26234ce475eee596"
USER lsmart
