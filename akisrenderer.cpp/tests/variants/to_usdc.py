import os
from pxr import Sdf, Usd
D = os.path.dirname(os.path.abspath(__file__))
Sdf.Layer.FindOrOpen(os.path.join(D, "varyant.usda")).Export(os.path.join(D, "varyant.usdc"))
st = Usd.Stage.Open(os.path.join(D, "varyant.usda"))
print("pxr bileşimi:", [str(p.GetPath()) for p in st.Traverse()])
