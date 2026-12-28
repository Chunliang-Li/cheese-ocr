"""Local PP-StructureV3 (PaddleX 3.8): replace only text recognition, never fetch models."""
from pathlib import Path
import os

os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
os.environ.setdefault("FLAGS_allocator_strategy", "auto_growth")
os.environ.setdefault("FLAGS_use_mkldnn", "0")
os.environ.setdefault("OMP_NUM_THREADS", "2")

import cv2
import numpy as np
import yaml

import offline
from static_front import DET_MAX_SIDE
from local_recognizer import DEFAULT, DEFAULT_VIEWS, ENGINE, WEIGHT, decode, load_recognizer
from paddlex.utils.deps import DependencyError
from paddlex.inference.pipelines.layout_parsing.pipeline_v2 import _LayoutParsingPipelineV2
from paddlex.inference.pipelines.ocr.pipeline import _OCRPipeline
from paddlex.inference.pipelines.table_recognition.pipeline_v2 import _TableRecognitionPipelineV2


class LocalRecognizer:
    """PaddleX predictor protocol. Both single BGR arrays and batches are iterables of results."""
    def __init__(self, device, profile, views, *, reader=None):
        self.reader = reader
        if reader is None:
            self.model, self.cs, self.cfg = load_recognizer(device, profile, views)
        else:
            self.cfg = reader.cfg
            if (self.cfg["profile"], self.cfg["views"], self.cfg["device"]) != (profile, views, device):
                raise ValueError("版面与文字识别器的模型或设备不一致")
        self.count = 0

    def __call__(self, images, *, return_word_box=False):
        if return_word_box:
            raise ValueError("cheese-ocr only supplies line boxes")
        images = [images] if isinstance(images, np.ndarray) else list(images)
        valid = [i for i, im in enumerate(images) if im.size and min(im.shape[:2]) > 1]
        crops = [np.ascontiguousarray(images[i]) for i in valid]
        if self.reader is not None:
            texts = self.reader.recognize(crops)
        else:
            texts = decode(self.model, self.cs, crops, self.cfg["mode"]) if crops else []
        self.count += len(crops)
        by_index = dict(zip(valid, texts, strict=True))
        for i in range(len(images)):
            # PaddleX requires a number at threshold 0. Neither decoder returns a calibrated score.
            yield dict(rec_text=by_index.get(i, ""), rec_score=0.0, vis_font=None)


class LocalModels:
    def create_model(self, config, **kwargs):
        path = config.get("model_dir")
        if not path or not Path(path).is_dir() or config.get("module_name") == "text_recognition":
            raise RuntimeError(f"Unpinned model requested: {config.get('model_name')}")
        # Paddle 3.4 on Windows can treat non-ASCII PIR filenames as empty JSON.
        # The entry points set the process directory once, before starting threads.
        if os.name == "nt" and not str(path).isascii():
            alias = Path(path).relative_to(offline.ROOT)
            if not str(alias).isascii() or not alias.is_dir() or not alias.samefile(path):
                raise RuntimeError("请从程序入口启动，以便读取本机模型文件")
            config = dict(config, model_dir=str(alias))
        return super().create_model(config, **kwargs)


class CheeseOCR(LocalModels, _OCRPipeline):
    def __init__(self, config, recognizer, **kwargs):
        self.recognizer = recognizer
        super().__init__(config, **kwargs)
        if self.use_textline_orientation and recognizer.cfg["profile"] == DEFAULT:
            # PaddleX 3.8 splits lists by batch index but broadcasts an ndarray.
            # Topk returns an N x 1 ndarray; otherwise OCR takes row 0 for every crop.
            ops = self.textline_orientation_model.postprocessors
            original_topk = ops["Topk"]

            def per_line_topk(*args, **options):
                ids, scores, labels = original_topk(*args, **options)
                return list(ids), scores, labels

            ops["Topk"] = per_line_topk

    def create_model(self, config, **kwargs):
        if config["module_name"] == "text_recognition":
            return self.recognizer
        return super().create_model(config, **kwargs)


def configure_ocr(config):
    ocr = config["SubPipelines"]["GeneralOCR"]
    ocr.update(batch_size=1, use_doc_preprocessor=False, use_textline_orientation=True)
    mods = ocr["SubModules"]
    mods["TextRecognition"] = dict(module_name="text_recognition", score_thresh=0.0)
    mods["TextDetection"].update(model_name="PP-OCRv6_small_det", model_dir=str(ENGINE/"models/det"),
                                 limit_type="max", limit_side_len=DET_MAX_SIDE, max_side_limit=DET_MAX_SIDE,
                                 thresh=.2, box_thresh=.45, unclip_ratio=1.4)
    mods["TextLineOrientation"].update(model_name="PP-LCNet_x1_0_textline_ori", model_dir=str(ENGINE/"models/cls"))
    return ocr


class OnDemand:
    """Only load a table branch on first use. Calls are on the one inference thread."""
    def __init__(self, factory):
        self.factory = factory
        self.predictor = None

    def __call__(self, *args, **kwargs):
        if self.predictor is None:
            self.predictor = self.factory()
            self.factory = None
        return self.predictor(*args, **kwargs)


class TextRunner:
    """Upright text workflows use the same local detector, orientation and CTC weights."""
    pipeline_name = "cheese-ocr-text"

    def __init__(self, device, profile, views=DEFAULT_VIEWS, shared=None):
        from types import SimpleNamespace
        cv2.setNumThreads(1)
        self.table_recognition_pipeline = SimpleNamespace(warnings=[], cell_reads=0)
        if shared is not None:
            self.rec = shared.rec
            self.general_ocr_pipeline = shared.general_ocr_pipeline
        else:
            self.rec = LocalRecognizer(device, profile, views)
            cfg = yaml.safe_load(offline._paddlex_pipeline_yaml().read_text(encoding="utf8"))
            device = self.rec.cfg["device"]
            self.general_ocr_pipeline = CheeseOCR(configure_ocr(cfg), self.rec, device=device,
                                                engine_config=offline._engine_config(device))
        self.cfg = self.rec.cfg

    def page(self, image):
        from types import SimpleNamespace
        from html import escape
        self.rec.count = 0
        result, = self.general_ocr_pipeline(image)
        if "error" in result:
            raise RuntimeError(result["error"])
        ocr = result.json["res"]
        data = dict(overall_ocr_res=ocr, layout_det_res={"boxes": []}, table_res_list=[], parsing_res_list=[])
        md = {"markdown_images": {}, "markdown_texts": "  \n".join(escape(s) for s in ocr["rec_texts"])}
        return SimpleNamespace(json={"res": data}, markdown=md)

    def close(self):
        pass


class LocalTables(LocalModels, _TableRecognitionPipelineV2):
    def __init__(self, *args, deferred=True, **kwargs):
        self.deferred = deferred
        super().__init__(*args, **kwargs)

    def create_model(self, config, **kwargs):
        load = super().create_model
        if self.deferred:
            return OnDemand(lambda: load(config, **kwargs))
        return load(config, **kwargs)

    def predict_single_table_recognition_res(self, image_array, overall_ocr_res, table_box, *args, **kwargs):
        # PaddleX 3.8 passes page-space OCR boxes into a crop-space splitter.
        self.offset = np.asarray([*table_box[:2], *table_box[:2]], dtype=np.float32)
        start = self.general_ocr_pipeline.text_rec_model.count
        try:
            return super().predict_single_table_recognition_res(
                image_array, overall_ocr_res, table_box, *args, **kwargs)
        except DependencyError as exc:
            if "scikit-learn" not in str(exc):
                raise
            # Official SLANeXt boxes do not need optional KMeans. Still match cheese-ocr text.
            self.warnings.append("格框聚类需要 scikit-learn，已改用 SLANeXt 自带格框，请复核表格")
            return super().predict_single_table_recognition_res(
                image_array, overall_ocr_res, table_box, use_e2e_wired_table_rec_model=True,
                use_e2e_wireless_table_rec_model=True, use_ocr_results_with_table_cells=False)
        finally:
            self.cell_reads += self.general_ocr_pipeline.text_rec_model.count - start

    def split_ocr_bboxes_by_table_cells(self, cells_det_results, overall_ocr_res, ori_img, k=2):
        boxes = np.asarray(overall_ocr_res["rec_boxes"]).reshape(-1, 4) - self.offset
        h, w = ori_img.shape[:2]
        local = dict(overall_ocr_res, rec_boxes=np.clip(boxes, 0, [w, h, w, h]))
        result = super().split_ocr_bboxes_by_table_cells(cells_det_results, local, ori_img, k)
        result["rec_boxes"] = (np.asarray(result["rec_boxes"]).reshape(-1, 4) + self.offset).tolist()
        return result


class LingStructure(LocalModels, _LayoutParsingPipelineV2):
    """Run the stock PP-StructureV3 predict, table matching and reading order code."""
    def __init__(self, device, profile, views=DEFAULT_VIEWS, *, reader=None):
        self.deferred = profile == DEFAULT
        cv2.setNumThreads(1)
        self.rec = LocalRecognizer(device, profile, views, reader=reader)
        self.cfg = self.rec.cfg
        self.cfg["layout_backend"] = "paddlex"
        device = self.cfg["device"]
        config = yaml.safe_load(offline._paddlex_pipeline_yaml().read_text(encoding="utf8"))
        if config["pipeline_name"] != "PP-StructureV3":
            raise RuntimeError("Expected PP-StructureV3 configuration")
        config.update(batch_size=1, use_doc_preprocessor=False, use_doc_orientation_classify=False,
                      use_doc_unwarping=False, use_region_detection=False, use_formula_recognition=False,
                      use_seal_recognition=False, use_chart_recognition=False, use_table_recognition=True,
                      markdown_ignore_labels=[])
        config["SubModules"]["LayoutDetection"] = offline.build_layout_config()
        config["SubPipelines"]["TableRecognition"] = offline.build_table_config()
        configure_ocr(config)
        super().__init__(config, device=device, engine_config=offline._engine_config(device))
        ocr = self.general_ocr_pipeline
        if ocr.text_rec_model is not self.rec or self.table_recognition_pipeline.general_ocr_pipeline is not ocr:
            raise RuntimeError("Text recognizer mismatch")
        print("PP-StructureV3 |", device, "|", profile, self.cfg["files"][WEIGHT],
              "|", self.cfg["mode"], self.cfg["num_classes"], flush=True)

    def create_pipeline(self, config, **kwargs):
        params = dict(device=self.device, engine_config=self.engine_config)
        if config["pipeline_name"] == "OCR":
            return CheeseOCR(config, self.rec, **params)
        if config["pipeline_name"] == "table_recognition_v2":
            tables = LocalTables(config, deferred=self.deferred, **params)
            if tables.general_ocr_pipeline is not None:
                raise RuntimeError("Unexpected built-in table OCR")
            tables.general_ocr_pipeline = self.general_ocr_pipeline
            tables.cell_reads = 0
            return tables
        raise RuntimeError("Unexpected non-local subpipeline")

    def close(self):
        if self.rec.reader is not None:
            self.rec.reader.close()
        super().close()

    def page(self, image):
        self.rec.count = self.table_recognition_pipeline.cell_reads = 0
        self.table_recognition_pipeline.warnings = []
        result, = self.predict(image, use_table_orientation_classify=False,
                               use_e2e_wired_table_rec_model=False, use_e2e_wireless_table_rec_model=False,
                               use_ocr_results_with_table_cells=True)
        if "error" in result:
            raise RuntimeError(result["error"])
        return result
