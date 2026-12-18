from pathlib import Path
import math, shutil
import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import Point, LineString
from PIL import Image, ImageOps, ImageDraw

def select_representatives(root):
    root=Path(root)
    out=root/'representative_buildings'; (out/'images').mkdir(parents=True,exist_ok=True)
    images=root/'openfacades/02_img/individual_building'
    selected=pd.read_csv(root/'openfacades/02_img/individual_building_select.csv')
    aov=pd.read_csv(root/'openfacades/01_data/aov.csv')
    data=selected.merge(aov,on=['pid','building_id'],how='left',validate='many_to_one')
    buildings=gpd.read_file(root/'footprints/buildings.geojson')
    metric_crs=buildings.estimate_utm_crs()
    if metric_crs is None: raise ValueError('Cannot determine projected CRS for building footprints')
    buildings=buildings.to_crs(metric_crs)
    geometries=dict(zip(buildings.building_id.astype(str),buildings.geometry))
    points=gpd.GeoSeries(gpd.points_from_xy(data.lng,data.lat),crs='EPSG:4326').to_crs(metric_crs)
    def metrics(geometry,point):
        if geometry is None or geometry.is_empty or point.is_empty: return (float('nan'),)*3
        polygons=list(geometry.geoms) if geometry.geom_type=='MultiPolygon' else [geometry]
        segments=[]
        for poly in polygons:
            if poly.geom_type!='Polygon': continue
            coords=list(poly.exterior.coords)
            for a,b in zip(coords,coords[1:]):
                dx=b[0]-a[0]; dy=b[1]-a[1]; length=math.hypot(dx,dy)
                if length<1: continue
                line=LineString([a,b]); segments.append((line.distance(point),-length,a,b,length))
        if not segments: return (float('nan'),)*3
        _,_,a,b,length=min(segments)
        mx=(a[0]+b[0])/2; my=(a[1]+b[1])/2
        vx=point.x-mx; vy=point.y-my; norm=math.hypot(vx,vy)
        if norm<1e-9: angle=90.0
        else:
            cosine=abs((vx*(-(b[1]-a[1]))+vy*(b[0]-a[0]))/(norm*length))
            angle=math.degrees(math.acos(min(1,max(0,cosine))))
        return point.distance(geometry),angle,length
    vals=[metrics(geometries.get(str(r.building_id)),pt) for r,pt in zip(data.itertuples(),points)]
    data[['distance_m','facing_angle_deg','wall_length_m']]=pd.DataFrame(vals,index=data.index)
    data=data.dropna(subset=['distance_m','facing_angle_deg']).copy()
    if data.empty: raise ValueError('No candidates with usable building geometry and camera coordinates')
    # Heuristic favors frontal view and reasonable distance; it is not a visual quality score.
    data['score']=0.7*(data.facing_angle_deg/90)+0.3*(np.minimum(abs(data.distance_m-15)/30,1))
    data=data.sort_values(['building_id','score','distance_m','image_name'])
    data['rank']=data.groupby('building_id').cumcount()+1
    data.to_csv(out/'ranked_candidates.csv',index=False)
    best=data[data['rank']==1].copy()
    for row in best.itertuples(): shutil.copy2(images/row.image_name,out/'images'/row.image_name)
    best.to_csv(out/'representative_index.csv',index=False)
    sample=best.sample(n=min(12,len(best)),random_state=42)
    sample.to_csv(out/'sample_index.csv',index=False)
    canvas=Image.new('RGB',(1200,960),'white'); draw=ImageDraw.Draw(canvas)
    for i,row in enumerate(sample.itertuples()):
        x=(i%4)*300; y=(i//4)*320
        im=ImageOps.contain(Image.open(images/row.image_name).convert('RGB'),(290,270)); canvas.paste(im,(x,y))
        draw.text((x+4,y+275),f'{i+1} angle {row.facing_angle_deg:.0f} deg  dist {row.distance_m:.1f} m',fill='black')
    canvas.save(out/'sample_contact.jpg',quality=90)
    print('candidates',len(data),'buildings',len(best),'missing',len(selected)-len(data))
    print('median angle',round(best.facing_angle_deg.median(),1),'median distance',round(best.distance_m.median(),1))

if __name__ == '__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('run_directory',type=Path)
    select_representatives(parser.parse_args().run_directory)
