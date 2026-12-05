#!/usr/bin/env python3
"""Long-form (~60 min) podcast script builder. All writing is done through llm.py (pluggable LLM backend; Codex CLI by default).
Usage: build_long_script.py <OUT> <DATE_CN> <source.md> [target_chars]
Steps: (1) gather public web sources (BBC/Guardian/Sky) -> OUT/src/   (2) the LLM plans segments -> OUT/plan/plan.json
       (3) the LLM writes each segment in parallel -> OUT/sections/NN/script.txt   (4) join -> OUT/script.txt
Segments are separated by a line '§§§' (qwen_tts.py turns it into a longer pause; stripped for edge-tts).
Env: LONG_WORKERS (default 6 parallel LLM runs), LONG_MAX_SEGMENTS (test only), LLM_TIMEOUT (default 600 s per call here),
     LONG_DEADLINE (default 1800 s wall clock for the whole script step), SOURCE_LABEL, PODCAST_TITLE, WEB_MAX."""
import sys, os, re, json, glob, subprocess, time, concurrent.futures as cf
OUT, DATE_CN, SRC = os.path.abspath(sys.argv[1]), sys.argv[2], os.path.abspath(sys.argv[3])
TARGET = int(sys.argv[4]) if len(sys.argv) > 4 else 19000
BASE = os.path.dirname(os.path.abspath(__file__)); PY = sys.executable
PODCAST_TITLE = os.environ.get("PODCAST_TITLE", "每日新闻播客")
SRC_LABEL = os.environ.get("SOURCE_LABEL", "每日简报")
EFFORT = os.environ.get("CODEX_EFFORT", "high")   # only used by the codex backend
WORKERS = int(os.environ.get("LONG_WORKERS", "6")); TMO = int(os.environ.get("LLM_TIMEOUT", "600"))
# Some LLM calls stall silently, so each call is capped at TMO and retried.
# DEADLINE: wall-clock budget for the whole script step; no new attempt starts once it is nearly used up,
# and the episode is assembled from whatever segments are done (opening + closing are guaranteed).
DEADLINE = int(os.environ.get("LONG_DEADLINE", "1800"))
RULES = (open(f"{BASE}/prompts/style_rules.txt", encoding="utf-8").read()
         .replace("{PODCAST_TITLE}", PODCAST_TITLE).replace("{SOURCE_LABEL}", SRC_LABEL))
T0 = time.time()
def log(m): print(f"[{time.time()-T0:6.0f}s] {m}", file=sys.stderr, flush=True)
def hz(s): return len(re.findall(r"[\u4e00-\u9fff]", s))

def left(): return DEADLINE - (time.time() - T0)
def ask_llm(workdir, outname, tries=3):
    """Run llm.py on workdir/prompt.txt; the final reply is saved as <outname>. Returns text or ''."""
    prompt = open(f"{workdir}/prompt.txt", encoding="utf-8").read()
    prompt += (f"\n\n【输出方式】以上就是全部材料。不要运行任何命令、不要读写文件、不要上网。"
               f"直接把最终结果（{'只输出 JSON 对象' if outname.endswith('.json') else '只输出正文纯文本'}）作为你的回复完整输出，不要加任何说明、前言或代码块标记。")
    p = f"{workdir}/{outname}"
    for t in range(tries):
        tmo = min(TMO, int(left()))
        if tmo < 120: break
        with open(f"{workdir}/llm.log", "a") as lg:
            lg.write(f"\n[attempt {t+1} timeout={tmo}s]\n")
        subprocess.run([PY, f"{BASE}/llm.py", "--out", p, "--workdir", workdir, "--log", f"{workdir}/llm.log",
                        "--timeout", str(tmo), "--effort", EFFORT], input=prompt, text=True)
        if os.path.exists(p) and os.path.getsize(p) > 50:
            txt = open(p, encoding="utf-8").read()
            txt = re.sub(r"^```[a-z]*\n|\n```\s*$", "", txt.strip())
            open(p, "w", encoding="utf-8").write(txt)
            return txt
    return ""

# ---------- 1) materials ----------
os.makedirs(f"{OUT}/src", exist_ok=True)
times = open(SRC, encoding="utf-8").read()
art_dir = os.path.join(os.path.dirname(SRC), "articles")
arts = "".join(f"\n\n【{SRC_LABEL}全文/摘录：{os.path.basename(f)}】\n" + open(f, encoding="utf-8", errors="replace").read()
               for f in sorted(glob.glob(f"{art_dir}/*.txt")) + sorted(glob.glob(f"{art_dir}/*.md")))
TIMES = f"【{SRC_LABEL}中文晨报】\n{times}\n{arts}".strip()
if not os.path.exists(f"{OUT}/src/web_index.md"):
    r = subprocess.run([PY, f"{BASE}/gather_sources.py", f"{OUT}/src", os.environ.get("WEB_MAX", "60")], capture_output=True, text=True, timeout=300)
    log((r.stdout + r.stderr).strip()[-300:])
WEB_INDEX = open(f"{OUT}/src/web_index.md", encoding="utf-8").read() if os.path.exists(f"{OUT}/src/web_index.md") else "（今天没有可用的网络补充来源）"
def web_text(i):
    p = f"{OUT}/src/web/{i}.txt"
    return open(p, encoding="utf-8").read() if os.path.exists(p) else ""
log(f"materials: times={len(TIMES)} chars, web index={len(WEB_INDEX)} chars")

# ---------- 2) plan ----------
PLAN_DIR = f"{OUT}/plan"; os.makedirs(PLAN_DIR, exist_ok=True)
plan_prompt = f"""你是一档普通话深度新闻播客的主编。请为「{PODCAST_TITLE}」{DATE_CN} 这一期（时长约六十分钟，口播稿总长约 {TARGET} 个汉字）制定分段大纲。

素材：下面先是今天的{SRC_LABEL}中文晨报和可得的{SRC_LABEL}原文/摘录（主线），再是今天从 BBC、《卫报》、天空新闻等公开网页抓取的英文报道索引（编号 W01 起），用来补充背景、细节、后续进展和{SRC_LABEL}没有覆盖的重要新闻。

要求：
1. 分段结构依次为：
   - 开场（kind=opening，约五百字）：问候、日期、今天节目的几大看点预告。
   - 今日要闻速览（kind=headlines，约一千二百字）：用较快的节奏把今天最重要的八到十条新闻各用两三句话过一遍。
   - 深度报道六到八段（kind=deep，每段一千八百到两千八百字）：每段围绕一个重大主题（可把同一主题的几条新闻合并），讲来龙去脉、各方说法、影响、对在英国生活的普通人意味着什么。优先选{SRC_LABEL}头版和要闻；如果{SRC_LABEL}材料不足以撑起深度，用网络来源补充细节。
   - 健康与国民医疗体系专题一段（kind=health，约一千五百到两千字）：今天和健康、医疗、国民医疗体系（NHS）、药物、公共卫生、社会照护相关的新闻；如果材料里确实没有，就改成别的民生话题，并在 scope 里说明。
   - 其他新闻综述一到两段（kind=roundup，每段一千五百到两千五百字）：国际、商业财经、科技、社会、文化体育等其余值得一听的新闻，可多用网络来源。
   - 评论与观点一段（kind=opinion，约一千字，可选）：{SRC_LABEL}社论、专栏作者的观点，要说明是谁的观点。
   - 结束语（kind=closing，约四百字）。
2. 各段之间内容不能重复：每条新闻只在一个深度/专题/综述段里详细讲（速览段只简述）。
3. 所有段的 target_chars 加起来约等于 {TARGET}。
4. 对每一段，在 web_ids 里列出要用到的网络来源编号（只能用索引里存在的编号，每段最多八个，最相关的放前面）；times_refs 写这段用到的{SRC_LABEL}条目标题关键词。
5. scope 用两三句话写清这段具体讲什么、讲哪些要点、角度是什么，以及要避开哪些属于其他段的内容。

只输出一个 JSON 对象，写入 plan.json，格式：
{{"segments":[{{"n":1,"kind":"opening","title":"……","scope":"……","times_refs":["……"],"web_ids":["W03"],"target_chars":500}}, ...]}}

==========
{TIMES}
==========
{WEB_INDEX}
"""
plan = None
if os.path.exists(f"{PLAN_DIR}/plan.json"):
    try: plan = json.load(open(f"{PLAN_DIR}/plan.json"))["segments"]
    except Exception: plan = None
if not plan:
    open(f"{PLAN_DIR}/prompt.txt", "w", encoding="utf-8").write(plan_prompt)
    for attempt in range(2):
        txt = ask_llm(PLAN_DIR, "plan.json", tries=2)
        m = re.search(r"\{.*\}", txt, re.S)
        try:
            plan = json.loads(m.group(0))["segments"]; assert len(plan) >= 5; break
        except Exception as e:
            log(f"plan parse failed ({e}); retry"); plan = None
            if os.path.exists(f"{PLAN_DIR}/plan.json"): os.remove(f"{PLAN_DIR}/plan.json")
if not plan:
    sys.exit("planning failed (see plan/llm.log)")
json.dump({"segments": plan}, open(f"{PLAN_DIR}/plan.json", "w"), ensure_ascii=False, indent=1)
tot = sum(int(s.get("target_chars", 0)) for s in plan)
if tot > 0 and abs(tot - TARGET) > TARGET * 0.1:   # rescale targets to hit the episode length
    for s in plan: s["target_chars"] = int(int(s.get("target_chars", 1500)) * TARGET / tot)
_cap = int(os.environ.get("LONG_MAX_SEGMENTS", "0"))
if _cap >= 2 and len(plan) > _cap: plan = plan[:_cap-1] + [plan[-1]]   # tests only: keep first N-1 + closing
log(f"plan: {len(plan)} segments, target sum={sum(int(s['target_chars']) for s in plan)}")
OUTLINE = "\n".join(f"第{i+1}段［{s.get('kind')}］{s.get('title')}：{s.get('scope')}" for i, s in enumerate(plan))

# ---------- 3) sections ----------
KIND_NOTE = {
 "opening": "这是节目开场：问候听众，说出节目名和日期（{DATE_CN}，英国时间），然后具体点出今天节目里最重要的三到五条新闻，每条一句话、要有实际内容（谁、发生了什么），不要空泛议论，营造早间节目的氛围。",
 "headlines": "这是“今日要闻速览”：节奏明快，每条新闻两三句话，条与条之间用自然口语过渡；不要展开分析，后面会有深度段落。",
 "deep": "这是深度报道段：先用一两句话交代新闻本身，然后展开讲来龙去脉和背景、关键事实和数字、各方的说法和反应、接下来可能怎么发展，以及对在英国生活的普通人（包括华人家庭）意味着什么；如涉及医疗卫生，讲清楚对国民医疗体系和患者的意义。",
 "health": "这是健康与国民医疗体系专题：把相关新闻讲深讲透，说明对患者、医护人员和国民医疗体系服务的实际影响；涉及药物或治疗的，只转述材料中的研究结论和专家说法，不给个人医疗建议。",
 "roundup": "这是其他新闻综述：每条新闻用一到三段讲清楚要点和意义，条与条之间用自然口语过渡，覆盖面要广。",
 "opinion": "这是评论与观点段：转述社论和专栏作者的主要论点，每个观点都要说明是谁的观点，保持中立，不加入你自己的立场。",
 "closing": "这是结束语：用几句话回顾今天最重要的两三件事，提一句接下来值得关注的事情，感谢收听，说明明天早上同一时间再见。不要引入新的新闻事实。",
}
def section_prompt(i, s):
    kind = s.get("kind", "deep"); tgt = int(s.get("target_chars", 1800))
    prev_t = plan[i-1]["title"] if i > 0 else "（无，这是第一段）"
    next_t = plan[i+1]["title"] if i + 1 < len(plan) else "（无，这是最后一段）"
    ids = [w for w in s.get("web_ids", []) if re.fullmatch(r"W\d+", str(w))][:8]
    web = ""; budget = 36000
    for w in ids:
        t = web_text(w)[: max(0, budget)]; budget -= len(t)
        if t: web += f"\n\n【网络来源 {w}】\n{t}"
    first = i == 0; last = i == len(plan) - 1
    cont = "" if first else "这一段是节目中间的一段，前面已经开过场：不要再问候听众、不要再报节目名和日期，开头用一两句自然的口语过渡（承接上一段，引出本段话题）即可。"
    end = "" if last else "这一段结尾不要说再见或总结全节目，最后一句可以自然收住本段话题即可。"
    return f"""你是经验丰富的普通话新闻主播兼撰稿人。现在为「{PODCAST_TITLE}」{DATE_CN} 这一期写其中的第 {i+1} 段（共 {len(plan)} 段）。

【全期大纲（只写你负责的这一段，其他段的内容不要展开，避免重复）】
{OUTLINE}

【你负责的段落】第{i+1}段［{kind}］{s.get('title')}
具体范围：{s.get('scope')}
{SRC_LABEL}相关条目：{'、'.join(map(str, s.get('times_refs', []))) or '见下方晨报'}
上一段：{prev_t}；下一段：{next_t}
写作要求：{KIND_NOTE.get(kind, KIND_NOTE['deep']).replace('{DATE_CN}', DATE_CN)}{cont}{end}
长度：这一段约 {tgt} 个汉字（不少于 {int(tgt*0.85)} 个汉字，不超过 {int(tgt*1.2)} 个汉字）。内容要充实，靠背景、细节和分析撑起篇幅，不要靠重复和空话凑字数。

{RULES}

以下是素材。
==========
{TIMES}
==========
{web if web else '（本段没有指定网络来源）'}
"""
def write_section(i):
    s = plan[i]; d = f"{OUT}/sections/{i+1:02d}"; os.makedirs(d, exist_ok=True)
    p = f"{d}/script.txt"; tgt = int(s.get("target_chars", 1800))
    if os.path.exists(p) and hz(open(p, encoding="utf-8").read()) >= tgt * 0.6:
        return i, open(p, encoding="utf-8").read()
    open(f"{d}/prompt.txt", "w", encoding="utf-8").write(section_prompt(i, s))
    best = ""
    for attempt in range(2):
        if os.path.exists(p): os.remove(p)
        txt = ask_llm(d, "script.txt", tries=3)
        if hz(txt) > hz(best): best = txt
        if hz(best) >= tgt * 0.7 or left() < 400: break
        log(f"section {i+1} short ({hz(txt)}/{tgt}); retrying")
        with open(f"{d}/prompt.txt", "a", encoding="utf-8") as f:
            f.write(f"\n\n【特别提醒】上一次写得太短了，只有约 {hz(txt)} 字。这次务必写够 {tgt} 个汉字左右，充分展开背景、细节和影响。\n")
    open(p, "w", encoding="utf-8").write(best)
    return i, best
texts = [""] * len(plan)
with cf.ThreadPoolExecutor(WORKERS) as ex:
    for i, t in ex.map(write_section, range(len(plan))):
        texts[i] = t; log(f"section {i+1}/{len(plan)} [{plan[i].get('kind')}] {plan[i].get('title')}: {hz(t)} 汉字 (target {plan[i]['target_chars']})")
missing = [i + 1 for i, t in enumerate(texts) if hz(t) < 100]
if hz(texts[-1]) < 100:   # closing must exist; use a neutral stock sign-off
    texts[-1] = (f"好，今天的{PODCAST_TITLE}就到这里。感谢你的收听，也希望今天的内容对你有帮助。\n\n"
                 "如果你正在开车或者通勤，路上注意安全。我们明天早上同一时间再见。")
if hz(texts[0]) < 100 or len(missing) > 3 or sum(hz(t) for t in texts) < min(TARGET, sum(int(x['target_chars']) for x in plan)) * 0.4:
    sys.exit(f"sections failed: {missing}")
def clean(t):
    t = re.sub(r"https?://\S+", "", t); t = re.sub(r"[*#>`]", "", t)
    t = re.sub(r"(?m)^[ \t]*[-•·][ \t]*", "", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()
script = "\n\n§§§\n\n".join(clean(t) for t in texts if hz(t) >= 100) + "\n"
open(f"{OUT}/script.txt", "w", encoding="utf-8").write(script)
log(f"script done: {hz(script)} 汉字, {len(script)} chars total, {len(plan)} segments, missing={missing}")
