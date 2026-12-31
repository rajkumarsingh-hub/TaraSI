import asyncio, json, os, subprocess
import edge_tts
WORK = os.path.dirname(os.path.abspath(__file__))
CHUNKS = [
 "Both wanted to reach home before dark.",
 "The proud one threw away the map.",
 "I know the way.",
 "He ignored the first sign.",
 "Then the second.",
 "The quiet one stopped, asked, and listened.",
 "One wrong step... and pride was stuck in the mud.",
 "Then a hand reached down.",
 "Not to mock. To help.",
 "Ego falls alone. Learning reaches back.",
]
VOICE = "en-US-GuyNeural"; RATE = "-12%"
async def main():
    meta = []
    for i, text in enumerate(CHUNKS):
        out = os.path.join(WORK, f"chunk{i}.mp3")
        c = edge_tts.Communicate(text, VOICE, rate=RATE, proxy=os.environ.get("https_proxy"))
        await c.save(out)
        d = float(subprocess.check_output(["ffprobe","-v","error","-show_entries",
            "format=duration","-of","csv=p=0",out]).decode().strip())
        meta.append({"i": i, "text": text, "file": out, "dur": d})
        print(i, round(d,2), text)
    json.dump({"voice": VOICE, "rate": RATE, "chunks": meta},
              open(os.path.join(WORK,"chunks.json"),"w"), indent=1)
asyncio.run(main())
