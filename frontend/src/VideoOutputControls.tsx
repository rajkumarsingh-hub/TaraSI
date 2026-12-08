export default function VideoOutputControls() {
  return <>
    <label>Target duration (seconds)<input id="videoDuration" type="number" min={1} max={30} defaultValue={15} required /></label>
    <label>Aspect ratio<select id="videoAspect" defaultValue="16:9"><option>16:9</option><option>9:16</option></select></label>
    <label>Frame rate<select id="videoFps" defaultValue="24"><option>24</option><option>30</option><option>25</option><option>60</option><option>50</option><option>15</option><option>12</option></select></label>
    <label>Resolution<select id="videoResolution" defaultValue="320p"><option value="320p">320p</option><option value="448p">448p</option><option value="576p">576p</option></select></label>
  </>
}
