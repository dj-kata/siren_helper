"""OCRエンジンの生成をまとめる。

onnxocr は onnxruntime の推論セッションをスレッド数の指定なしで作る。
その場合、セッションごとに物理コア数ぶんのスレッドが立ち、待機中も空回りするため、
アプリ全体で CPU を使い切ってしまう（検出・認識・角度判定 × 読み取り箇所の数だけ立つ）。
ここでスレッド数を絞り、空回りを止めたセッションを作る。
"""

import os

from src.logger import get_logger


logger = get_logger(__name__)

# 1回のOCRは小さな切り抜きなので、数スレッドで足りる。
OCR_INTRA_OP_THREADS = max(1, min(4, (os.cpu_count() or 4) // 4))
_patched = False


def _limited_session(self, model_dir, use_gpu):
    import onnxruntime

    if use_gpu:
        providers = [("CUDAExecutionProvider", {"cudnn_conv_algo_search": "DEFAULT"}), "CPUExecutionProvider"]
    else:
        providers = ["CPUExecutionProvider"]
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = OCR_INTRA_OP_THREADS
    options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    options.add_session_config_entry("session.inter_op.allow_spinning", "0")
    return onnxruntime.InferenceSession(model_dir, options, providers=providers)


def _patch_session_options():
    global _patched
    if _patched:
        return
    from onnxocr.predict_base import PredictBase

    PredictBase.get_onnx_session = _limited_session
    _patched = True
    logger.info("OCRセッション: intra_op_threads=%s spinning=off", OCR_INTRA_OP_THREADS)


def create_ocr_engine():
    _patch_session_options()
    from onnxocr.onnx_paddleocr import ONNXPaddleOcr

    return ONNXPaddleOcr(use_gpu=False, lang="japan", show_log=False)
