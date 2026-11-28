#!/bin/sh
# Build a local whisper.cpp HTTP server for the Jetson Nano 4GB.
# CPU-only, tiny Q5_1 (~31 MB). Does not touch motors / safety / GPU.
set -eu

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="${WHISPER_SRC:-$ROOT/.references/whisper.cpp}"
TAG="${WHISPER_TAG:-v1.5.5}"
MODEL_NAME="${WHISPER_MODEL:-ggml-tiny-q5_1.bin}"
MODEL_URL="${WHISPER_MODEL_URL:-https://huggingface.co/ggerganov/whisper.cpp/resolve/main/${MODEL_NAME}}"
JOBS="${WHISPER_JOBS:-2}"

echo "whisper.cpp setup"
echo "  src:   $SRC"
echo "  tag:   $TAG"
echo "  model: $MODEL_NAME"

if ! command -v git >/dev/null 2>&1; then
    echo "error: git is required" >&2
    exit 1
fi
if ! command -v g++ >/dev/null 2>&1; then
    echo "error: g++ is required" >&2
    exit 1
fi

mkdir -p "$ROOT/.references" "$ROOT/data"

if [ -d "$SRC/.git" ]; then
    cur="$(git -C "$SRC" describe --tags --exact-match 2>/dev/null || true)"
    if [ "$cur" != "$TAG" ]; then
        echo "existing clone is '$cur', fetching $TAG"
        git -C "$SRC" fetch --depth 1 origin "refs/tags/$TAG:refs/tags/$TAG"
        git -C "$SRC" checkout -f "$TAG"
    else
        echo "clone already at $TAG"
    fi
else
    rm -rf "$SRC"
    git clone --depth 1 --branch "$TAG" https://github.com/ggerganov/whisper.cpp.git "$SRC"
fi

mkdir -p "$SRC/models"
cd "$SRC"
# JetPack 4.5: cmake 3.10 cannot parse v1.5.5 CMakeLists
# (add_compile_definitions needs 3.12). Use the Makefile (CPU NEON).
# gcc 7.5 on aarch64 has no vld1q_*_x2 (those arrive in gcc 8).
# Keep the aarch64 vaddvq_* path; only swap the x2/x4 load macros
# to the portable ggml_vld1q_* helpers already in this file.
python3 - "$SRC/ggml-quants.c" <<'PY'
import sys
path = sys.argv[1]
with open(path, "r") as handle:
    src = handle.read()
marker = "#define ggml_vld1q_s16_x2 vld1q_s16_x2"
if "GGML_GCC7_X2_LOADS" in src:
    print("ggml-quants.c already patched for gcc < 8")
    sys.exit(0)
if marker not in src:
    sys.stderr.write("ggml-quants.c: expected gcc8 x2 macros missing\n")
    sys.exit(1)
old = """#else

#define ggml_int16x8x2_t  int16x8x2_t
#define ggml_uint8x16x2_t uint8x16x2_t
#define ggml_uint8x16x4_t uint8x16x4_t
#define ggml_int8x16x2_t  int8x16x2_t
#define ggml_int8x16x4_t  int8x16x4_t

#define ggml_vld1q_s16_x2 vld1q_s16_x2
#define ggml_vld1q_u8_x2  vld1q_u8_x2
#define ggml_vld1q_u8_x4  vld1q_u8_x4
#define ggml_vld1q_s8_x2  vld1q_s8_x2
#define ggml_vld1q_s8_x4  vld1q_s8_x4
#define ggml_vqtbl1q_s8   vqtbl1q_s8
#define ggml_vqtbl1q_u8   vqtbl1q_u8

#endif
"""
new = """#else

#if defined(__GNUC__) && !defined(__clang__) && (__GNUC__ < 8)
#define GGML_GCC7_X2_LOADS 1
typedef struct ggml_int16x8x2_t { int16x8_t val[2]; } ggml_int16x8x2_t;
typedef struct ggml_uint8x16x2_t { uint8x16_t val[2]; } ggml_uint8x16x2_t;
typedef struct ggml_uint8x16x4_t { uint8x16_t val[4]; } ggml_uint8x16x4_t;
typedef struct ggml_int8x16x2_t { int8x16_t val[2]; } ggml_int8x16x2_t;
typedef struct ggml_int8x16x4_t { int8x16_t val[4]; } ggml_int8x16x4_t;
inline static ggml_int16x8x2_t ggml_vld1q_s16_x2(const int16_t * ptr) {
    ggml_int16x8x2_t res; res.val[0] = vld1q_s16(ptr); res.val[1] = vld1q_s16(ptr + 8); return res;
}
inline static ggml_uint8x16x2_t ggml_vld1q_u8_x2(const uint8_t * ptr) {
    ggml_uint8x16x2_t res; res.val[0] = vld1q_u8(ptr); res.val[1] = vld1q_u8(ptr + 16); return res;
}
inline static ggml_uint8x16x4_t ggml_vld1q_u8_x4(const uint8_t * ptr) {
    ggml_uint8x16x4_t res; res.val[0] = vld1q_u8(ptr); res.val[1] = vld1q_u8(ptr + 16);
    res.val[2] = vld1q_u8(ptr + 32); res.val[3] = vld1q_u8(ptr + 48); return res;
}
inline static ggml_int8x16x2_t ggml_vld1q_s8_x2(const int8_t * ptr) {
    ggml_int8x16x2_t res; res.val[0] = vld1q_s8(ptr); res.val[1] = vld1q_s8(ptr + 16); return res;
}
inline static ggml_int8x16x4_t ggml_vld1q_s8_x4(const int8_t * ptr) {
    ggml_int8x16x4_t res; res.val[0] = vld1q_s8(ptr); res.val[1] = vld1q_s8(ptr + 16);
    res.val[2] = vld1q_s8(ptr + 32); res.val[3] = vld1q_s8(ptr + 48); return res;
}
#define ggml_vqtbl1q_s8   vqtbl1q_s8
#define ggml_vqtbl1q_u8   vqtbl1q_u8
#else
#define ggml_int16x8x2_t  int16x8x2_t
#define ggml_uint8x16x2_t uint8x16x2_t
#define ggml_uint8x16x4_t uint8x16x4_t
#define ggml_int8x16x2_t  int8x16x2_t
#define ggml_int8x16x4_t  int8x16x4_t
#define ggml_vld1q_s16_x2 vld1q_s16_x2
#define ggml_vld1q_u8_x2  vld1q_u8_x2
#define ggml_vld1q_u8_x4  vld1q_u8_x4
#define ggml_vld1q_s8_x2  vld1q_s8_x2
#define ggml_vld1q_s8_x4  vld1q_s8_x4
#define ggml_vqtbl1q_s8   vqtbl1q_s8
#define ggml_vqtbl1q_u8   vqtbl1q_u8
#endif

#endif
"""
if old not in src:
    sys.stderr.write("ggml-quants.c: aarch64 x2 macro block not found\n")
    sys.exit(1)
with open(path, "w") as handle:
    handle.write(src.replace(old, new, 1))
print("patched ggml-quants.c x2 loads for gcc < 8")
PY
# No CUDA: Nano GPU is already used by CSI / nvargus.
rm -rf "$SRC/build"
make -j"$JOBS" server

BIN="$SRC/server"
if [ ! -x "$BIN" ]; then
    echo "error: server binary missing at $BIN" >&2
    exit 1
fi
echo "built $BIN"

MODEL="$SRC/models/$MODEL_NAME"
if [ -f "$MODEL" ]; then
    size="$(wc -c < "$MODEL")"
    if [ "$size" -lt 1000000 ]; then
        echo "model looks truncated ($size bytes), re-downloading"
        rm -f "$MODEL"
    fi
fi
if [ ! -f "$MODEL" ]; then
    echo "downloading $MODEL_URL"
    if command -v curl >/dev/null 2>&1; then
        curl -L --fail --retry 3 -o "$MODEL" "$MODEL_URL"
    else
        wget -O "$MODEL" "$MODEL_URL"
    fi
fi
size="$(wc -c < "$MODEL")"
if [ "$size" -lt 1000000 ]; then
    echo "error: model download failed ($size bytes)" >&2
    exit 1
fi
echo "model ok ($size bytes)"
echo "next: $ROOT/scripts/run_whisper.sh"
