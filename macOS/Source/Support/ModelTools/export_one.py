# SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
"""Export a single verified Paddle inference package to CPU ONNX in FP32."""
from pathlib import Path
import sys
import paddle2onnx
import onnx
src=Path(sys.argv[1]); dst=Path(sys.argv[2])
tmp=dst.with_suffix('.partial.onnx')
paddle2onnx.export(str(src/'inference.json'),str(src/'inference.pdiparams'),
                   str(tmp),opset_version=17,optimize_tool="none",enable_optimize=False,enable_onnx_checker=True)
onnx.checker.check_model(str(tmp))
g=onnx.load(str(tmp)).graph
for kind,items in [('in',g.input),('out',g.output)]:
    for v in items:
        t=v.type.tensor_type
        print(kind,v.name,t.elem_type,[d.dim_value or d.dim_param for d in t.shape.dim])
print('nodes',len(g.node),sorted(set(n.domain for n in g.node)))
tmp.rename(dst)
