"""Normalize Paddle2ONNX 2.1.0's SLANeXt Loop metadata for ORT. No trained tensors changed."""
import onnx as ox
import sys
m=ox.load(sys.argv[1])
loop,=[n for n in m.graph.node if n.op_type=='Loop']
body=loop.attribute[0].g
assert len(body.input)==11 and len(body.output)==10
# The iteration number and condition must be scalars. Paddle2ONNX leaves
# one-element boolean values on both sides of Loop, with scalar annotations.
def scalar(graph, name):
    producer,=[it for it in graph.node if name in it.output]
    pos=next(i for i,v in enumerate(graph.node) if name in v.output)
    new=name+'_before_reshape'
    producer.output[list(producer.output).index(name)]=new
    graph.initializer.append(ox.helper.make_tensor(name+'_scalar',ox.TensorProto.INT64,[0],[]))
    graph.node.insert(pos+1,ox.helper.make_node('Reshape',[new,name+'_scalar'],[name]))
scalar(body,body.output[0].name)
scalar(m.graph,loop.input[1])
body.input[0].type.tensor_type.shape.ClearField('dim')
# The last two states are dummy scalars in iteration 0 and then have shape
# [batch,8] and [batch,50]. Neither is a learned parameter.
for v in list(body.input)[-2:]: v.type.tensor_type.ClearField('shape')
ox.checker.check_model(m)
ox.save(m,sys.argv[2])
