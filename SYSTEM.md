# System Profile & Recommendations for Bob

Detected on **2026-12-23** using read-only commands.

## Hardware & Software

| Component | Detected Value |
| :--- | :--- |
| **OS** | Fedora release 44 (Forty Four) with XFCE |
| **CPU** | Intel(R) Pentium(R) Gold 7505 @ 2.00GHz (2 cores / 4 threads, x86_64) |
| **RAM** | 3.4 GiB total (~2.6 GiB used, ~827 MiB available at check time) |
| **Swap** | 3.4 GiB (`zram0`, ~2.0 GiB used at check time) |
| **GPU / VRAM** | Intel Tiger Lake-LP GT2 [UHD Graphics G4] (integrated, no discrete VRAM; no `nvidia-smi`/`rocm-smi`) |
| **Disk (root / home)** | `/dev/nvme0n1p3` — 117G total, 42G used, **76G available** (36% used) |
| **Extra storage** | `mmcblk0p1` — 476.7G (not mounted in this view) |
| **Python** | Python 3.14.7 |
| **Audio Server** | PipeWire + WirePlumber (`/usr/bin/pipewire`, `/usr/bin/wireplumber`) |
| **Microphone (ALSA)** | `sof-hda-dsp`: HDA Analog (dev 0), DMIC (dev 6), DMIC16kHz (dev 7) |
| **Speakers (ALSA)** | `sof-hda-dsp`: HDA Analog (dev 0), HDMI 1–3 (dev 3–5), HDA Analog Deep Buffer (dev 31) |

> **Note on audio session:** `pactl` / `wpctl` did not return active session devices from the restricted check environment, so default sink/source names should be confirmed in a normal user terminal when we reach Phase 2.

---

## Recommendations for This Hardware

Your machine has plenty of disk space (76 GB free) and a capable 2-core/4-thread Tiger Lake CPU, so the main bottleneck is **RAM (3.4 GiB total)**. To keep the desktop responsive and avoid heavy swapping, we should keep Bob's entire memory footprint around **0.8–1.5 GiB**.

### 1. Runtime: `llama.cpp` (recommended over Ollama)
- **Why:** Lighter idle memory footprint, direct control over threads (`-t 4`) and context length (`-c 2048`), and easy to run purely offline via `llama-server` or `llama-cli`.
- **Execution:** CPU-only (4 threads). Integrated UHD Graphics G4 has no CUDA/ROCm support, and sharing RAM with Vulkan generally gives modest or no gain at this size.

### 2. Model Size & Quantization (all under 1 GB except noted)
| Option | Quantization | Download / Disk | Est. RAM (`n_ctx=2048`) | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Qwen2.5-0.5B-Instruct** *(Recommended start)* | `Q4_K_M` | ~400 MB | ~550–700 MB | Fast on CPU, fits comfortably in RAM with desktop apps open. |
| **Llama-3.2-1B-Instruct** | `Q4_K_M` | ~750–800 MB | ~1.0–1.2 GB | Better conversational quality; still under 1 GB download. |
| **Qwen2.5-1.5B-Instruct** | `Q4_K_M` | ~1.0 GB | ~1.3–1.6 GB | Strongest small model here, but tight on 3.4 GiB RAM (may use zram swap). |

### 3. Voice & Wake-Word Stack (CPU-friendly)
- **STT (Phase 2):** `faster-whisper` (`tiny.en`, `int8`, ~75 MB) or `whisper.cpp` (`ggml-tiny.en-q5_1`, ~32 MB).
- **TTS (Phase 2):** `Piper` (fast on CPU, minimal RAM, ~60 MB voice model).
- **Wake word (Phase 3):** `openWakeWord` (lightweight ONNX model on CPU).

> **Python note:** You have Python **3.14.7**. Some ML/audio wheels (e.g., `faster-whisper`, `onnxruntime`, `openwakeword`) can lag behind the newest Python minor release. When we create the venv in Phase 1/2, we will check wheel availability before installing anything.

---

## Status

Waiting for your approval on:
1. Runtime: `llama.cpp`
2. Starting model: `Qwen2.5-0.5B-Instruct (Q4_K_M)` (or `Llama-3.2-1B-Instruct (Q4_K_M)`)
3. Project location: `/home/AS/.gemini/antigravity/scratch/bob`
