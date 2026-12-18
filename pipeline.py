#!/usr/bin/env python3
"""Small-area street-view experiment. Coordinates are latitude, longitude."""
import argparse, csv, json, math, sys, signal
from datetime import datetime, timezone
from pathlib import Path
import cv2, geopandas as gpd, h3, pandas as pd
from streetlevel import streetview
from zensvi.transform import ImageTransformer

def main():
    ap=argparse.ArgumentParser(description='Retrieve panoramas for a bounding rectangle and crop buildings.')
    ap.add_argument('--top-left', nargs=2, type=float, metavar=('LAT','LON'), required=True)
    ap.add_argument('--bottom-right', nargs=2, type=float, metavar=('LAT','LON'), required=True)
    ap.add_argument('--output', type=Path, default=None)
    ap.add_argument('--openfacades-dir', type=Path, default=Path.home()/'OpenFACADES', help='Path to an OpenFACADES checkout')
    ap.add_argument('--zoom',type=int,choices=range(6),default=2)
    args=ap.parse_args(); north,west=args.top_left; south,east=args.bottom_right
    if not (-90<=south<north<=90 and -180<=west<east<=180): ap.error('top-left must be north and west of bottom-right; antimeridian crossing is not supported')
    root=(args.output or Path(__file__).resolve().parent/'runs'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')).expanduser().resolve()
    if root.exists() and any(root.iterdir()): raise SystemExit(f'Output is not empty: {root}; choose a new directory')
    for p in ['panoramas','metadata','roads','footprints']+[f'perspective/{x}' for x in ['forward','right','backward','left']]: (root/p).mkdir(parents=True,exist_ok=True)
    polygon=h3.LatLngPoly([(south,west),(south,east),(north,east),(north,west)])
    cells=sorted(h3.polygon_to_cells(polygon,12))
    if not cells: cells=[h3.latlng_to_cell((north+south)/2,(west+east)/2,12)]
    print('H3 cells:',len(cells),flush=True)
    rows=[]; queries=[]; views=[]; seen=set(); transformer=ImageTransformer(root/'panoramas',root/'perspective')
    def timeout_handler(signum, frame):
        raise TimeoutError('H3 cell processing exceeded 45 seconds')
    signal.signal(signal.SIGALRM, timeout_handler)
    for cell_number,cell in enumerate(cells,1):
        if cell_number % 100 == 0: print(f'Processing cell {cell_number}/{len(cells)}, downloaded {len(rows)}',flush=True)
        lat,lon=h3.cell_to_latlng(cell); q={'h3':cell,'query_lat':lat,'query_lon':lon}
        try:
            signal.alarm(45)
            p=streetview.find_panorama(lat,lon,radius=30,search_third_party=False)
            if p is None: q['status']='no_result'; queries.append(q); continue
            candidates=[p]+(p.historical or []); dated=[x for x in candidates if x.date and x.date.year]
            p=max(dated,key=lambda x:(x.date.year,x.date.month or 0,x.date.day or 0)) if dated else p
            q['pid']=p.id
            if p.id in seen: q['status']='duplicate'; queries.append(q); continue
            p=streetview.find_panorama_by_id(p.id)
            if p is None: q['status']='refetch_failed'; queries.append(q); continue
            if not (south<=p.lat<=north and west<=p.lon<=east): q['status']='outside_bbox'; queries.append(q); continue
            dest=root/'panoramas'/f'{p.id}.jpg'; streetview.download_panorama(p,str(dest),zoom=args.zoom)
            img=cv2.imread(str(dest))
            if img is None: raise ValueError('Downloaded image cannot be read')
            seen.add(p.id); q['status']='downloaded'; queries.append(q)
            row={'pid':p.id,'lat':p.lat,'lng':p.lon,'heading':p.heading,'date':str(p.date) if p.date else '', 'h3_query':cell,'h3_photo':h3.latlng_to_cell(p.lat,p.lon,12),'source':p.source,'copyright':p.copyright_message,'image_path':str(dest.relative_to(root))}
            rows.append(row)
            # A panorama link approximates local street direction. It is not a road-geometry match.
            if p.links and p.heading is not None:
                link=min(p.links,key=lambda x:x.direction%(2*math.pi)); bearing=math.degrees(link.direction)%360
                for view,offset in [('forward',0),('right',90),('backward',180),('left',-90)]:
                    target=(bearing+offset)%360; theta=(target-math.degrees(p.heading))%360
                    image=transformer.perspective(img,90,theta,0,768,1024)
                    output=root/'perspective'/view/f'{p.id}.jpg'
                    if not cv2.imwrite(str(output),image): raise OSError(f'Failed to write {output}')
                    views.append({'pid':p.id,'view':view,'reference_bearing_deg':bearing,'target_bearing_deg':target,'theta_deg':theta,'fov_deg':90,'pitch_deg':0,'width':1024,'height':768,'reference_method':'streetview_link_proxy','reference_neighbor':link.pano.id,'image_path':str(output.relative_to(root)),'review':'unverified road and panorama heading convention'})
            print(f'{len(rows)} downloaded: {p.id}',flush=True)
        except Exception as e:
            q['status']='error'; q['error']=f'{type(e).__name__}: {e}'; queries.append(q); print('Error',cell,q['error'],flush=True)
        finally:
            signal.alarm(0)
    pd.DataFrame(queries).to_csv(root/'metadata/queries.csv',index=False)
    pd.DataFrame(rows).to_csv(root/'metadata/panoramas.csv',index=False)
    pd.DataFrame(views,columns=['pid','view','reference_bearing_deg','target_bearing_deg','theta_deg','fov_deg','pitch_deg','width','height','reference_method','reference_neighbor','image_path','review']).to_csv(root/'metadata/perspective.csv',index=False)
    (root/'metadata/run.json').write_text(json.dumps({'top_left':args.top_left,'bottom_right':args.bottom_right,'h3_resolution':12,'zoom':args.zoom,'h3_cells':len(cells),'queried':len(queries),'downloaded':len(rows),'created_utc':datetime.now(timezone.utc).isoformat()},indent=2))
    if not rows: raise SystemExit(f'No panoramas downloaded. Check {root}/metadata/queries.csv')
    missing=[r['pid'] for r in rows if r['heading'] is None]
    if missing: raise SystemExit(f'Missing panorama headings for {missing}. Images and metadata saved; building processing stopped.')
    repo=args.openfacades_dir.expanduser().resolve()
    if not (repo/'run_local.py').is_file(): raise SystemExit(f'OpenFACADES run_local.py not found in {repo}')
    sys.path.insert(0,str(repo)); from run_local import run_local
    from overturemaps.core import geodataframe
    # The library returns buildings overlapping the bbox; 100 m buffer for nearby facades.
    import pyproj
    from shapely.geometry import box
    bbox=gpd.GeoSeries([box(west,south,east,north)],crs='EPSG:4326'); utm=bbox.estimate_utm_crs(); bounds=bbox.to_crs(utm).buffer(100).to_crs('EPSG:4326').total_bounds
    print('Downloading Overture buildings for',bounds.tolist(),flush=True)
    g=geodataframe('building',bbox=tuple(bounds))
    if g.empty: raise SystemExit(f'No building footprints returned. Images and metadata remain in {root}')
    if g.crs is None: g=g.set_crs('EPSG:4326')
    g[['id','geometry']].rename(columns={'id':'building_id'}).to_file(root/'footprints/buildings.geojson',driver='GeoJSON')
    pd.DataFrame(rows)[['pid','lat','lng','heading']].to_csv(root/'metadata/openfacades.csv',index=False)
    run_local(root/'panoramas',root/'metadata/openfacades.csv',root/'openfacades',root/'footprints/buildings.geojson',source='gsv')
    selected_file=root/'openfacades/02_img/individual_building_select.csv'
    if not selected_file.exists():
        print('No selected building crops produced; representative selection skipped.',flush=True)
    elif pd.read_csv(selected_file).empty:
        print('No building crops passed filtering; representative selection skipped.',flush=True)
    else:
        from select_representative import select_representatives
        select_representatives(root)
    print('Finished:',root,flush=True)

if __name__=='__main__': main()
