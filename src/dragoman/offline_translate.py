"""`dragoman file`: a recording in any format FFmpeg reads -> interpretation audio aligned to its
timeline (+ SRT subtitles). The arguments are parsed by dragoman/cli.py."""
from dragoman.glossaries import resolve
from dragoman.i18n import t
from dragoman.langs import pair
from dragoman.media import MediaError
from dragoman.offline import InterpretError, interpret_file

WHY = {"no-audio": ("这个文件里没有声音。", "There is no sound in that file."),
       "unreadable": ("读不了这个文件：它可能不是录音或视频，或者坏了。", "That file could not be read: it may not be a recording or a video, or it is damaged."),
       "no-speech": ("里面没听到有人说话。--direction 是源语言，选对了吗？", "No speech was heard in it. --direction is the source language: is it right?"),
       "mt": ("翻译 server 没有响应。", "The translation server did not answer."),
       "tts": ("一句也没合成出来。", "No sentence could be synthesized."),
       "model-missing": ("缺少模型：运行 dragoman check 看缺哪个。", "A model is missing: dragoman check says which.")}


def run(args):
    try:
        res = interpret_file(args.audio, args.direction, args.out, layout=args.layout, clone_audio=args.clone_audio,
                             clone_text=args.clone_text, max_speed=args.max_speed, write_srt=not args.no_srt,
                             glossary=resolve(args.glossary, *pair(args.direction)), clone_lang=args.clone_lang)
    except ValueError as e:   # a glossary id that names nothing
        raise SystemExit(str(e)) from None
    except (MediaError, InterpretError) as e:
        raise SystemExit(t(*WHY[e.code]) + (f"\n  {e.detail}" if e.detail else "")) from None
    sped = sum(1 for p in res["placements"] if p.speed > 1.001)
    pushed = sum(1 for (a, _, _), p in zip(res["sentences"], res["placements"]) if p.start > a + 0.05)
    print(t(f"-> {args.out}  （{len(res['sentences'])} 句，{sped} 句提速，{pushed} 句顺延）",
            f"-> {args.out}  ({len(res['sentences'])} sentences, {sped} sped up, {pushed} pushed later)"))
    return 0
