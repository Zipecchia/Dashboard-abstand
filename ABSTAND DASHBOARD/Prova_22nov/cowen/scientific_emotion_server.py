"""
Scientific Emotion Recognition Server for TouchDesigner
======================================================
Hybrid HSEmotion-ONNX + FACS Action Units Pipeline:
- Facial Emotion Recognition: HSEmotionRecognizer('enet_b0_8_va_mtl') [AffectNet / IEEE TAC]
- Facial Geometry & FACS: MediaPipe FaceLandmarker (face_landmarker.task)
  with 478 3D landmarks, 52 blendshapes, and 4x4 facial transformation matrixes.
- Speech Gate: Anti-"O" vowel filter preventing speech false-positives on Surprise/Fear.
- Baseline Calibration: 45-frame automatic calibration centering Arousal around 0.0 at rest,
  combined with head kinetic energy and eye aperture (AU05 - AU43).
- 5 Composite States: concentration, doubt, interest, tension, apathy (0.0 to 1.0).
- Temporal Filter: Exponential Moving Average (EMA, alpha=0.25) on all channels.
- Transport: WebSocket on ws://127.0.0.1:8765
- Input: Binary JPEG frames
- Output: Flat JSON string with rounded 4-decimal float channels.
"""

import os
import sys
import json
import time
import asyncio
import logging
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import cv2

# Import MediaPipe Tasks Vision
import mediapipe as mp
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision as mp_vision

# Import HSEmotion ONNX
from hsemotion_onnx.facial_emotions import HSEmotionRecognizer
import websockets

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S"
)
logger = logging.getLogger("ScientificEmotionServer")

# Model configuration
LANDMARKER_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/face_landmarker/"
    "face_landmarker/float16/1/face_landmarker.task"
)
DEFAULT_LANDMARKER_FILENAME = "face_landmarker.task"
FER_MODEL_NAME = "enet_b0_8_va_mtl"

# Constants
EMA_ALPHA = 0.25
CALIBRATION_FRAMES = 45
SPEECH_THRESHOLD = 0.10
SURPRISE_THRESHOLD = 0.18

# Emotion labels in HSEmotion order
EMOTION_NAMES = [
    "Anger",
    "Contempt",
    "Disgust",
    "Fear",
    "Happiness",
    "Neutral",
    "Sadness",
    "Surprise"
]

WS_HOST = "127.0.0.1"
WS_PORT = 8765


def ensure_landmarker_model() -> str:
    """Ensure the MediaPipe FaceLandmarker model file exists locally."""
    script_dir = Path(__file__).parent.resolve()
    model_path = script_dir / DEFAULT_LANDMARKER_FILENAME
    
    if not model_path.exists():
        logger.info(f"Downloading MediaPipe FaceLandmarker model from {LANDMARKER_MODEL_URL}...")
        urllib.request.urlretrieve(LANDMARKER_MODEL_URL, str(model_path))
        logger.info(f"Downloaded FaceLandmarker model ({model_path.stat().st_size} bytes)")
    
    return str(model_path)


class EmotionPipeline:
    def __init__(self, landmarker_model_path: str, fer_model_name: str = FER_MODEL_NAME):
        logger.info(f"Loading official pretrained model: HSEmotionRecognizer('{fer_model_name}')...")
        self.fer = HSEmotionRecognizer(model_name=fer_model_name)
        
        logger.info(f"Loading MediaPipe FaceLandmarker from {landmarker_model_path}...")
        base_options = mp_python.BaseOptions(model_asset_path=landmarker_model_path)
        options = mp_vision.FaceLandmarkerOptions(
            base_options=base_options,
            running_mode=mp_vision.RunningMode.IMAGE,
            num_faces=1,
            output_face_blendshapes=True,
            output_facial_transformation_matrixes=True
        )
        self.landmarker = mp_vision.FaceLandmarker.create_from_options(options)
        
        # State tracking
        self.reset()
        
        logger.info("Models loaded successfully. Warming up inference engine...")
        self._warmup()
        logger.info("Warmup complete. Pipeline ready for ultra-low latency hybrid inference.")

    def reset(self):
        """Reset temporal filters and baseline calibration state."""
        self.ema_state: Optional[Dict[str, float]] = None
        self.prev_matrix: Optional[np.ndarray] = None
        self.calibration_samples: List[float] = []
        self.calibration_z_samples: List[float] = []
        self.baseline_arousal: float = 0.0
        self.baseline_z: float = 0.0
        self.is_calibrated: bool = False

    def _warmup(self):
        """Warm up ONNX runtime and MediaPipe LiteRT delegates to eliminate cold start."""
        script_dir = Path(__file__).parent.resolve()
        test_face = script_dir / "test_face.jpg"
        if test_face.exists():
            img_bgr = cv2.imread(str(test_face))
            img_rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
        else:
            img_rgb = np.zeros((224, 224, 3), dtype=np.uint8)

        mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=img_rgb)
        self.landmarker.detect(mp_img)
        self.fer.predict_emotions(img_rgb[:224, :224], logits=False)
        self.reset()

    def process_jpeg(self, jpeg_bytes: bytes) -> dict:
        """
        Decodes binary JPEG frame, detects face landmarks with MediaPipe FaceLandmarker,
        crops face bounding box with a 10% margin, extracts FACS Action Units,
        runs HSEmotion ONNX, applies Speech Gate, baseline calibration, composite states,
        and temporal EMA filtering.
        """
        # 1. Decode JPEG binary with OpenCV
        nparr = np.frombuffer(jpeg_bytes, dtype=np.uint8)
        bgr = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if bgr is None:
            raise ValueError("Failed to decode binary JPEG frame.")

        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        h_img, w_img = rgb.shape[:2]

        # 2. Face Landmark Detection with MediaPipe FaceLandmarker
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        res = self.landmarker.detect(mp_image)

        # Default neutral fallbacks if no face detected in frame
        if not res.face_landmarks or len(res.face_landmarks) == 0:
            self.prev_matrix = None
            raw_output = {
                "Anger": 0.0,
                "Contempt": 0.0,
                "Disgust": 0.0,
                "Fear": 0.0,
                "Happiness": 0.0,
                "Neutral": 1.0,
                "Sadness": 0.0,
                "Surprise": 0.0,
                "Valence": 0.0,
                "Arousal": 0.0,
                "Arousal_Calibrated": 0.0,
                "is_speaking": 0.0,
                "state_concentration": 0.0,
                "state_doubt": 0.0,
                "state_interest": 0.0,
                "state_tension": 0.0,
                "state_apathy": 0.0,
                "AU01": 0.0,
                "AU04": 0.0,
                "AU06": 0.0,
                "AU07": 0.0,
                "AU12": 0.0,
                "AU14": 0.0,
                "AU15": 0.0,
                "AU24": 0.0,
                "AU26": 0.0,
            }
            return self._apply_ema(raw_output)

        landmarks = res.face_landmarks[0]
        blendshapes_list = res.face_blendshapes[0] if res.face_blendshapes else []
        matrix = res.facial_transformation_matrixes[0] if res.facial_transformation_matrixes else None

        # 3. Calculate bounding box from 478 landmarks with 10% margin
        xs = [lm.x * w_img for lm in landmarks]
        ys = [lm.y * h_img for lm in landmarks]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        bw = max_x - min_x
        bh = max_y - min_y

        margin_x = 0.10 * bw
        margin_y = 0.10 * bh
        x1 = max(0, int(round(min_x - margin_x)))
        y1 = max(0, int(round(min_y - margin_y)))
        x2 = min(w_img, int(round(max_x + margin_x)))
        y2 = min(h_img, int(round(max_y + margin_y)))

        face_crop = rgb[y1:y2, x1:x2]
        if face_crop.size == 0 or face_crop.shape[0] < 10 or face_crop.shape[1] < 10:
            face_crop = rgb

        # 4. Predict emotions with HSEmotion (logits=False for normalized softmax probabilities)
        _, raw_scores = self.fer.predict_emotions(face_crop, logits=False)
        emotions = {name: float(raw_scores[i]) for i, name in enumerate(EMOTION_NAMES)}
        raw_valence = float(raw_scores[8])
        raw_arousal = float(raw_scores[9])

        # 5. Extract FACS Action Units from 52 blendshapes (0.0 to 1.0)
        bs = {c.category_name: float(c.score) for c in blendshapes_list}

        AU01_InnerBrow = bs.get("browInnerUp", 0.0)
        AU02_OuterBrow = (bs.get("browOuterUpLeft", 0.0) + bs.get("browOuterUpRight", 0.0)) / 2.0
        AU04_BrowLowerer = (bs.get("browDownLeft", 0.0) + bs.get("browDownRight", 0.0)) / 2.0
        AU05_UpperLid = (bs.get("eyeWideLeft", 0.0) + bs.get("eyeWideRight", 0.0)) / 2.0
        AU06_CheekRaiser = (bs.get("cheekSquintLeft", 0.0) + bs.get("cheekSquintRight", 0.0)) / 2.0
        AU07_LidTightener = (bs.get("eyeSquintLeft", 0.0) + bs.get("eyeSquintRight", 0.0)) / 2.0
        AU09_NoseWrinkler = (bs.get("noseSneerLeft", 0.0) + bs.get("noseSneerRight", 0.0)) / 2.0
        AU12_LipCornerPuller = (bs.get("mouthSmileLeft", 0.0) + bs.get("mouthSmileRight", 0.0)) / 2.0

        diff_smile = abs(bs.get("mouthSmileLeft", 0.0) - bs.get("mouthSmileRight", 0.0))
        diff_dimple = abs(bs.get("mouthDimpleLeft", 0.0) - bs.get("mouthDimpleRight", 0.0))
        AU14_Asymmetry = min(1.0, (diff_smile + diff_dimple) / 2.0)

        AU15_LipCornerDepressor = (bs.get("mouthFrownLeft", 0.0) + bs.get("mouthFrownRight", 0.0)) / 2.0

        press_mean = (bs.get("mouthPressLeft", 0.0) + bs.get("mouthPressRight", 0.0)) / 2.0
        AU24_LipPressor = min(1.0, (press_mean + bs.get("mouthRollLower", 0.0)) / 2.0)

        AU26_JawDrop = bs.get("jawOpen", 0.0)
        AU43_EyeClosure = (bs.get("eyeBlinkLeft", 0.0) + bs.get("eyeBlinkRight", 0.0)) / 2.0
        speech_mouth = max(bs.get("mouthFunnel", 0.0), bs.get("mouthPucker", 0.0))

        # 6. Speech Gate (Anti-"O" vowel filter)
        upper_surprise = (AU01_InnerBrow + AU02_OuterBrow + AU05_UpperLid) / 3.0
        is_speech_active = (AU26_JawDrop > SPEECH_THRESHOLD or speech_mouth > SPEECH_THRESHOLD)

        if is_speech_active and (upper_surprise < SURPRISE_THRESHOLD):
            scale_ratio = max(0.0, min(1.0, upper_surprise / SURPRISE_THRESHOLD))
            orig_surprise = emotions["Surprise"]
            orig_fear = emotions["Fear"]
            
            new_surprise = orig_surprise * scale_ratio
            new_fear = orig_fear * scale_ratio
            
            subtracted_prob = (orig_surprise - new_surprise) + (orig_fear - new_fear)
            emotions["Surprise"] = new_surprise
            emotions["Fear"] = new_fear
            emotions["Neutral"] += subtracted_prob

        is_speaking_val = 1.0 if is_speech_active else 0.0

        # 7. Head Motion & Pose Analysis from 4x4 Transformation Matrix
        head_speed = 0.0
        head_energy = 0.0
        roll_deg = 0.0
        pitch_deg = 0.0
        curr_z = 0.0

        if matrix is not None:
            curr_t = matrix[:3, 3]
            curr_R = matrix[:3, :3]
            curr_z = float(abs(curr_t[2]))

            # Euler angles: pitch and roll
            pitch_deg = float(np.degrees(np.arctan2(curr_R[2, 1], curr_R[2, 2])))
            roll_deg = float(np.degrees(np.arctan2(curr_R[1, 0], curr_R[0, 0])))

            if self.prev_matrix is not None:
                prev_t = self.prev_matrix[:3, 3]
                prev_R = self.prev_matrix[:3, :3]
                
                trans_diff = float(np.linalg.norm(curr_t - prev_t))
                rot_diff = float(np.linalg.norm(curr_R - prev_R))
                
                # Normalize head velocity to roughly [0.0, 1.0]
                head_speed = float(np.clip(trans_diff * 0.15 + rot_diff * 0.6, 0.0, 1.0))
                head_energy = float(head_speed ** 2)

            self.prev_matrix = matrix.copy()

        # 8. Baseline Calibration for Arousal (first 45 valid frames)
        eye_aperture = AU05_UpperLid - AU43_EyeClosure
        combined_arousal_raw = raw_arousal + (0.30 * eye_aperture) + (0.20 * head_energy)

        if not self.is_calibrated:
            self.calibration_samples.append(combined_arousal_raw)
            if curr_z > 0:
                self.calibration_z_samples.append(curr_z)
                
            self.baseline_arousal = float(np.mean(self.calibration_samples))
            if self.calibration_z_samples:
                self.baseline_z = float(np.mean(self.calibration_z_samples))
                
            if len(self.calibration_samples) >= CALIBRATION_FRAMES:
                self.is_calibrated = True
                logger.info(
                    f"Baseline calibration completed on {CALIBRATION_FRAMES} frames. "
                    f"Arousal baseline: {self.baseline_arousal:.4f}, Z baseline: {self.baseline_z:.2f} cm"
                )

        arousal_calibrated = float(np.clip(combined_arousal_raw - self.baseline_arousal, -1.0, 1.0))

        # 9. Compute 5 Composite States (0.0 to 1.0)
        # 9a. state_concentration: AU04 + AU07 + AU24 with closed mouth (penalized by AU26 and AU12)
        base_concentration = (AU04_BrowLowerer * 0.40 + AU07_LidTightener * 0.30 + AU24_LipPressor * 0.30) * 2.0
        mouth_open_smile_penalty = min(1.0, AU26_JawDrop * 1.5 + AU12_LipCornerPuller * 1.5)
        state_concentration = float(np.clip(base_concentration * (1.0 - mouth_open_smile_penalty), 0.0, 1.0))

        # 9b. state_doubt: AU14 asymmetry, brow outer difference, AU04, AU07, and Contempt
        brow_asymmetry = abs(bs.get("browOuterUpLeft", 0.0) - bs.get("browOuterUpRight", 0.0))
        onnx_contempt = emotions.get("Contempt", 0.0)
        raw_doubt = (
            AU14_Asymmetry * 0.25
            + brow_asymmetry * 0.30
            + AU04_BrowLowerer * 0.15
            + AU07_LidTightener * 0.10
            + onnx_contempt * 0.20
        ) * 1.8
        state_doubt = float(np.clip(raw_doubt, 0.0, 1.0))

        # 9c. state_interest: AU01 + AU02 + head tilt / approach with open eyes (penalized by AU43)
        brow_interest = (AU01_InnerBrow + AU02_OuterBrow) / 2.0
        head_tilt = float(np.clip((abs(roll_deg) / 12.0) * 0.7 + (max(0.0, pitch_deg) / 15.0) * 0.3, 0.0, 1.0))
        approach = 0.0
        if self.baseline_z > 0 and curr_z > 0:
            approach = float(np.clip((self.baseline_z - curr_z) / 8.0, 0.0, 1.0))
        head_interest = float(np.clip(0.60 * head_tilt + 0.40 * approach + 0.15, 0.0, 1.0))
        eye_open_factor = float(np.clip(1.0 - AU43_EyeClosure * 1.5, 0.0, 1.0))
        raw_interest = (brow_interest * 0.55 + head_interest * 0.45) * eye_open_factor * 1.5
        state_interest = float(np.clip(raw_interest, 0.0, 1.0))

        # 9d. state_tension: AU04 + AU24 + AU07 + Anger and Fear
        facs_tension = (AU04_BrowLowerer * 0.40 + AU24_LipPressor * 0.35 + AU07_LidTightener * 0.25)
        onnx_tension = max(emotions["Anger"], emotions["Fear"]) * 0.70 + (emotions["Anger"] + emotions["Fear"]) * 0.30
        raw_tension = (facs_tension * 0.55 + onnx_tension * 0.45) * 1.8
        state_tension = float(np.clip(raw_tension, 0.0, 1.0))

        # 9e. state_apathy: muscle inactivity, low head speed, partial eye closure (AU43), low/neg arousal
        expressive_aus = [
            AU01_InnerBrow, AU02_OuterBrow, AU04_BrowLowerer, AU05_UpperLid,
            AU06_CheekRaiser, AU07_LidTightener, AU09_NoseWrinkler, AU12_LipCornerPuller,
            AU15_LipCornerDepressor, AU24_LipPressor, AU26_JawDrop, speech_mouth
        ]
        mean_expressive = float(np.mean(expressive_aus))
        muscle_inactivity = float(np.clip(1.0 - (mean_expressive / 0.10), 0.0, 1.0))
        head_stillness = float(np.clip(1.0 - (head_speed / 0.08), 0.0, 1.0))
        
        # Partial eye closure (peaking around AU43 = 0.4)
        partial_closure = float(np.clip(1.0 - abs(AU43_EyeClosure - 0.40) / 0.35, 0.0, 1.0))
        negative_arousal = float(np.clip(-arousal_calibrated / 0.30, 0.0, 1.0))

        raw_apathy = (
            muscle_inactivity * 0.35
            + head_stillness * 0.25
            + partial_closure * 0.20
            + negative_arousal * 0.20
        )
        state_apathy = float(np.clip(raw_apathy, 0.0, 1.0))

        # 10. Assemble complete raw output dictionary
        raw_output = {
            # 8 ONNX emotions corrected by Speech Gate
            "Anger": emotions["Anger"],
            "Contempt": emotions["Contempt"],
            "Disgust": emotions["Disgust"],
            "Fear": emotions["Fear"],
            "Happiness": emotions["Happiness"],
            "Neutral": emotions["Neutral"],
            "Sadness": emotions["Sadness"],
            "Surprise": emotions["Surprise"],
            # Valence & Arousal
            "Valence": raw_valence,
            "Arousal": raw_arousal,
            "Arousal_Calibrated": arousal_calibrated,
            # Speech activity
            "is_speaking": is_speaking_val,
            # 5 Composite States
            "state_concentration": state_concentration,
            "state_doubt": state_doubt,
            "state_interest": state_interest,
            "state_tension": state_tension,
            "state_apathy": state_apathy,
            # Primary Action Units
            "AU01": AU01_InnerBrow,
            "AU04": AU04_BrowLowerer,
            "AU06": AU06_CheekRaiser,
            "AU07": AU07_LidTightener,
            "AU12": AU12_LipCornerPuller,
            "AU14": AU14_Asymmetry,
            "AU15": AU15_LipCornerDepressor,
            "AU24": AU24_LipPressor,
            "AU26": AU26_JawDrop,
        }

        # 11. Apply Exponential Moving Average (EMA, alpha=0.25)
        return self._apply_ema(raw_output)

    def _apply_ema(self, raw_output: Dict[str, float]) -> Dict[str, float]:
        """Applies exponential moving average to all channels and rounds to 4 decimals."""
        if self.ema_state is None:
            self.ema_state = dict(raw_output)
        else:
            for k, val in raw_output.items():
                self.ema_state[k] = EMA_ALPHA * val + (1.0 - EMA_ALPHA) * self.ema_state.get(k, val)

        return {k: round(float(v), 4) for k, v in self.ema_state.items()}


async def websocket_handler(websocket, pipeline: EmotionPipeline):
    client_ip = websocket.remote_address
    logger.info(f"Client connected from {client_ip}. Starting fresh baseline calibration.")
    pipeline.reset()
    frame_count = 0
    t_start = time.perf_counter()

    try:
        async for message in websocket:
            if not isinstance(message, bytes):
                logger.warning("Received non-binary message, expecting JPEG bytes.")
                continue

            t_frame_start = time.perf_counter()
            try:
                result = pipeline.process_jpeg(message)
                json_response = json.dumps(result)
                await websocket.send(json_response)
                
                frame_count += 1
                dt_ms = (time.perf_counter() - t_frame_start) * 1000
                if frame_count % 100 == 0:
                    fps = frame_count / (time.perf_counter() - t_start)
                    logger.info(f"Processed {frame_count} frames (~{fps:.1f} FPS, latest {dt_ms:.2f} ms)")

            except Exception as e:
                logger.error(f"Error processing frame: {e}")
                err_payload = json.dumps({"error": str(e)})
                await websocket.send(err_payload)

    except websockets.exceptions.ConnectionClosed:
        logger.info(f"Client disconnected ({client_ip}). Processed {frame_count} total frames.")
    except Exception as e:
        logger.error(f"Unexpected connection error ({client_ip}): {e}")


async def main():
    landmarker_path = ensure_landmarker_model()
    pipeline = EmotionPipeline(landmarker_model_path=landmarker_path, fer_model_name=FER_MODEL_NAME)

    server = await websockets.serve(
        lambda ws: websocket_handler(ws, pipeline),
        host=WS_HOST,
        port=WS_PORT,
        max_size=16 * 1024 * 1024,  # 16 MB max frame size
        ping_interval=None          # Disable ping timeouts for heavy TouchDesigner streams
    )

    logger.info(f"Hybrid Emotion Server listening on ws://{WS_HOST}:{WS_PORT}")
    logger.info("Ready for TouchDesigner binary JPEG frames. Press Ctrl+C to terminate.")

    try:
        await asyncio.Future()  # run forever
    except asyncio.CancelledError:
        pass
    finally:
        server.close()
        await server.wait_closed()
        logger.info("WebSocket server stopped cleanly.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Server terminated by user (KeyboardInterrupt).")
