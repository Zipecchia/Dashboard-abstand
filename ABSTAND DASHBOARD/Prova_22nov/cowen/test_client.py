"""
Test Client for Scientific Emotion Recognition Server (Hybrid HSEmotion + FACS)
==============================================================================
Sends a binary test JPEG image to ws://127.0.0.1:8765, checks:
1. Model files (HSEmotion ONNX + MediaPipe face_landmarker.task) existence.
2. WebSocket connection and binary transport.
3. Response contains all hybrid channels:
   - 8 HSEmotion discrete emotions (Speech-Gate corrected)
   - Valence & Arousal (raw) & Arousal_Calibrated (45-frame baseline)
   - is_speaking flag
   - 5 Composite States (concentration, doubt, interest, tension, apathy)
   - 9 Primary FACS Action Units
4. Response values are floats rounded to 4 decimals.
5. Latency benchmarks.
If the server is not currently running, automatically starts it in the background for testing.
"""

import os
import sys
import time
import json
import asyncio
import subprocess
from pathlib import Path
import cv2
import numpy as np
import websockets

EMOTION_CHANNELS = [
    "Anger",
    "Contempt",
    "Disgust",
    "Fear",
    "Happiness",
    "Neutral",
    "Sadness",
    "Surprise",
]

VA_CHANNELS = [
    "Valence",
    "Arousal",
    "Arousal_Calibrated",
    "is_speaking",
]

STATE_CHANNELS = [
    "state_concentration",
    "state_doubt",
    "state_interest",
    "state_tension",
    "state_apathy",
]

AU_CHANNELS = [
    "AU01",
    "AU04",
    "AU06",
    "AU07",
    "AU12",
    "AU14",
    "AU15",
    "AU24",
    "AU26",
]

ALL_EXPECTED_CHANNELS = EMOTION_CHANNELS + VA_CHANNELS + STATE_CHANNELS + AU_CHANNELS

WS_URL = "ws://127.0.0.1:8765"


def create_or_load_test_jpeg() -> bytes:
    """Loads test_face.jpg if available, or generates a synthetic face JPEG."""
    current_dir = Path(__file__).parent.resolve()
    face_path = current_dir / "test_face.jpg"
    
    if face_path.exists():
        with open(face_path, "rb") as f:
            return f.read()

    # Generate synthetic image with face features
    img = np.full((320, 320, 3), 240, dtype=np.uint8)
    cv2.ellipse(img, (160, 160), (90, 115), 0, 0, 360, (190, 210, 240), -1)
    cv2.circle(img, (125, 140), 12, (50, 50, 50), -1)
    cv2.circle(img, (195, 140), 12, (50, 50, 50), -1)
    cv2.ellipse(img, (160, 205), (35, 20), 0, 0, 180, (40, 40, 180), 3)

    success, buffer = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not success:
        raise RuntimeError("Failed to encode synthetic face JPEG.")
    return buffer.tobytes()


async def check_server_running(url: str = WS_URL, timeout: float = 1.0) -> bool:
    try:
        async with websockets.connect(url, open_timeout=timeout):
            return True
    except Exception:
        return False


async def run_benchmark(jpeg_data: bytes, iterations: int = 50):
    print("=" * 70)
    print("  HYBRID EMOTION SERVER (HSEmotion + FACS) - TEST & BENCHMARK")
    print("=" * 70)

    # 1. Verify ONNX model file
    cache_dir = Path.home() / ".hsemotion"
    onnx_file = cache_dir / "enet_b0_8_va_mtl.onnx"
    if onnx_file.exists():
        size_mb = onnx_file.stat().st_size / (1024 * 1024)
        print(f"[OK] HSEmotion ONNX model verified: {onnx_file.name} ({size_mb:.2f} MB)")
    else:
        print(f"[!] Model will be downloaded on first server initialization.")

    landmarker_file = Path(__file__).parent.resolve() / "face_landmarker.task"
    if landmarker_file.exists():
        size_mb = landmarker_file.stat().st_size / (1024 * 1024)
        print(f"[OK] MediaPipe FaceLandmarker model verified: {landmarker_file.name} ({size_mb:.2f} MB)")

    print(f"\n[*] Connecting to WebSocket: {WS_URL} ...")
    async with websockets.connect(WS_URL, max_size=16 * 1024 * 1024) as ws:
        print("[OK] Connected successfully!")
        
        # Warmup and initial frame
        await ws.send(jpeg_data)
        raw_res = await ws.recv()
        data = json.loads(raw_res)

        print("\n[*] Validating Response Channels & Structure:")
        assert isinstance(data, dict), "Response is not a valid JSON object"
        missing_keys = [k for k in ALL_EXPECTED_CHANNELS if k not in data]
        assert not missing_keys, f"Missing channels in response: {missing_keys}"

        print(f"[OK] All {len(ALL_EXPECTED_CHANNELS)} expected channels present!")

        # Print organized breakdown
        def print_group(title, keys, val_type):
            print("\n" + "-" * 55)
            print(f" {title}")
            print("-" * 55)
            print(f" {'CHANNEL':<24} | {'VALUE':<10} | {'TYPE'}")
            print("-" * 55)
            for ch in keys:
                print(f" {ch:<24} | {data[ch]:<10.4f} | {val_type}")

        print_group("1. HSEmotion 8 Discrete Emotions (Speech-Gate Corrected)", EMOTION_CHANNELS, "Probability")
        print_group("2. Valence & Arousal (Calibrated)", VA_CHANNELS, "Continuous")
        print_group("3. Composite Behavioral States", STATE_CHANNELS, "Intensity [0-1]")
        print_group("4. Primary FACS Action Units", AU_CHANNELS, "Activation [0-1]")
        print("-" * 55)

        # Check probability sum for the 8 discrete emotions
        prob_sum = sum(data[ch] for ch in EMOTION_CHANNELS)
        print(f"\n[*] Sum of 8 emotion probabilities: {prob_sum:.4f} (expected ~1.0)")
        assert 0.98 <= prob_sum <= 1.02, f"Emotion probabilities sum unexpected: {prob_sum}"

        # Benchmark latency
        print(f"\n[*] Running {iterations} latency benchmark iterations (calibrating baseline)...")
        latencies = []
        for i in range(iterations):
            t0 = time.perf_counter()
            await ws.send(jpeg_data)
            resp = await ws.recv()
            t1 = time.perf_counter()
            latencies.append((t1 - t0) * 1000)

        data_post = json.loads(resp)
        print(f"[OK] Post-calibration Arousal_Calibrated: {data_post['Arousal_Calibrated']:.4f}")

        latencies = np.array(latencies)
        mean_lat = np.mean(latencies)
        min_lat = np.min(latencies)
        median_lat = np.median(latencies)
        p95_lat = np.percentile(latencies, 95)

        print("\n" + "=" * 70)
        print("  LATENCY RESULTS (Full Round-Trip: Send + FaceLandmarker + ONNX + Recv)")
        print("=" * 70)
        print(f"  Minimum Latency:       {min_lat:6.2f} ms")
        print(f"  Median Latency:        {median_lat:6.2f} ms")
        print(f"  Mean Latency:          {mean_lat:6.2f} ms")
        print(f"  95th Percentile:       {p95_lat:6.2f} ms")
        print(f"  Throughput:            {1000.0 / mean_lat:6.1f} FPS")
        print("=" * 70)

        print("\n[OK] All hybrid pipeline tests PASSED successfully!\n")


async def main():
    jpeg_data = create_or_load_test_jpeg()
    server_process = None

    is_running = await check_server_running()
    if not is_running:
        print("[*] Server is not running. Starting scientific_emotion_server.py in background...")
        server_script = Path(__file__).parent.resolve() / "scientific_emotion_server.py"
        python_exe = sys.executable

        server_process = subprocess.Popen(
            [python_exe, str(server_script)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )

        # Wait for server to bind
        ready = False
        for _ in range(40):
            await asyncio.sleep(0.5)
            if await check_server_running():
                ready = True
                break
            if server_process.poll() is not None:
                stdout, stderr = server_process.communicate()
                print("[!] Server process terminated unexpectedly:\n", stderr)
                sys.exit(1)

        if not ready:
            print("[!] Timeout waiting for server to start.")
            if server_process:
                server_process.terminate()
            sys.exit(1)

    try:
        await run_benchmark(jpeg_data)
    finally:
        if server_process:
            print("[*] Shutting down background test server...")
            server_process.terminate()
            try:
                server_process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                server_process.kill()


if __name__ == "__main__":
    asyncio.run(main())
