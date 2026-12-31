import sys, subprocess, math
sys.path.insert(0,'.')
from engine import *
# 4s loop, hero sprinting side view, ground dashes at stance-foot speed
proc=subprocess.Popen(["ffmpeg","-y","-v","error","-f","rawvideo","-pix_fmt","rgb24","-s","720x1280","-r","30","-i","-","-c:v","libx264","-preset","fast","-crf","20","-pix_fmt","yuv420p","-movflags","+faststart","../gait-test.mp4"],stdin=subprocess.PIPE)
for i in range(120):
    t=i/30; ph=t*1.5
    ctx=Ctx((9,12,20),(15,19,30))
    ctx.text((540,300),"RUN CYCLE TEST",52,(220,230,245,255),"ExtraBold",spacing=4)
    off=(t*840)%190
    for k in range(-1,8):
        x=-off+k*190
        ctx.rect([x,1240,x+64,1246],fill=(130,144,170,90))
        ctx.rect([x+95,1330,x+159,1336],fill=(130,144,170,45))
    ctx.rect([0,1200,1080,1205],fill=(52,140,134,220))
    layer,ld=figure_layer()
    draw_figure(ld,540,1200,620,WHITE,gait_pose(ph,0.95),facing=1,token=TEAL,shoe=TEAL)
    composite_figure(ctx,layer,1200,glow=0.55,reflect=0.28,shadow_x=[(540,170)])
    img=ctx.finish(vignette=0.35).resize((720,1280))
    proc.stdin.write(img.tobytes())
proc.stdin.close(); proc.wait()
print("gait clip done")
