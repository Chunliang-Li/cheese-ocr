"""Per-component crop normalization; two planes emphasize shape and relative width."""
import numpy as np, cv2
LABELS=["other","ȵ","ɲ","ŋ","n","ɳ","‘","6","’","ˈ","ʰ","1","ɽ","[","]","〔","〕","(",")","【","】","〈","〉","ɿ","ʅ","l","0","9","5","3","2","4","7","8","b","p","ʔ","k","t","f","j","m","u","ɛ"]
def crop32(gray,seg,x,y,w,h,idx,threshold):
    u=max(0,y-1);d=min(y+h+1,gray.shape[0]);l=max(0,x-1);r=min(gray.shape[1],x+w+1)
    own=np.uint8(seg[u:d,l:r]==idx);inside=cv2.dilate(own,np.ones((3,3),np.uint8))
    area=gray[u:d,l:r].astype(np.float32);black=float(area[own>0].min());white=max(float(threshold)+1.,float(area.max()))
    ink=np.uint8(np.clip((white-area)*(255./max(18.,white-black)),0,255))*inside
    a=np.zeros((2,32,32),np.uint8);s=28./max(h,w)
    for j,(sx,sy) in enumerate(((s,s),(23./w,27./h))):
        mat=np.float32([[sx,0,15.5-sx*(x-l+(w-1)*.5)],[0,sy,15.5-sy*(y-u+(h-1)*.5)]])
        a[j]=cv2.warpAffine(ink,mat,(32,32),flags=cv2.INTER_LINEAR)
    return a
def parts(gray):
    top,mask=cv2.threshold(gray,0,255,cv2.THRESH_BINARY_INV|cv2.THRESH_OTSU)
    _,seg,stats,_=cv2.connectedComponentsWithStats(mask,connectivity=8);height,width=gray.shape
    for idx,(x,y,w,h,area) in enumerate(stats[1:].tolist(),1):
        if area<4 or h<3 or w<2 or w>1.85*h:continue
        yield (x,y,w,h,area),crop32(gray,seg,x,y,w,h,idx,top)
def eligible(q,ht,wd):
    x,y,w,h,area=q
    if h>=.30*ht and h<=ht and w<=1.55*h:return True
    return .10*ht<=h<.52*ht and y<.47*ht and y+h<.72*ht and w<.49*ht
