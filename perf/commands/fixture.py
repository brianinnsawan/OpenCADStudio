"""Build two synthetic DXFs for the repeated-reference test. No customer data."""
from pathlib import Path
import sys
import ezdxf
from ezdxf import xref
from ezdxf.units import FT, M
root=Path(sys.argv[1]).resolve()
root.mkdir()
scale=.0009998784
def line_grid(doc,count,step):
    # Slightly slanted short segments. Distinct host and reference spacing.
    ms=doc.modelspace()
    for i in range(count):
        x,y=(i%500)*step,(i//500)*step
        ms.add_line((x,y),(x+.75*step,y+.7*step))
ref=ezdxf.new('R2018',units=M)
line_grid(ref,167000,300)
ref.saveas(root/'floor.dxf')
del ref
host=ezdxf.new('R2018',units=FT)
host.layers.add('Alternate')
line_grid(host,217000,.34)
xref.attach(host,block_name='floor',filename='floor.dwg',insert=(0,0),scale=scale)
for i in range(1,12):
    host.modelspace().add_blockref('floor',((i%4)*200,(i//4)*200),dxfattribs=dict(layer='0' if i<6 else 'Alternate',xscale=scale,yscale=scale,zscale=scale,rotation=12.94 if i==11 else 0))
host.set_modelspace_vport(height=720,center=(375,250))
host.saveas(root/'normal.dxf')
for i in range(5):
    host.modelspace().add_line((76000000+i*5,76000000+i*6),(76000001+i*5,76000001+i*6))
host.saveas(root/'far.dxf')
