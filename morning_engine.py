"""One original message per Indian morning. No external API or copied quotes."""
from datetime import timezone
import math
import os
import random
from PIL import Image, ImageDraw

# The scheduled expression identifies the morning batch even when Actions starts it late.
MORNING_CRON = "30 1 * * *"
MESSAGES = (
    ("Start small enough to start today.", "Pick one thing you've been putting off. Give it five minutes before breakfast."),
    ("You can learn in public.", "Ask the question you almost kept to yourself. Someone else may be wondering too."),
    ("Give the first ten minutes to your own idea.", "Before the group chats get busy, put one thought on paper."),
    ("A slow morning still leaves room for a good day.", "Choose one useful thing you can finish before lunch."),
    ("Today you get another try.", "Yesterday's attempt showed you where to begin. Change one thing and try again."),
    ("Take the first step while the plan is still messy.", "Write the first line, open the file or put on your shoes. You can adjust as you go."),
    ("Your quiet practice counts.", "Keep a tiny record of today's effort. In a month you'll have evidence of your progress."),
    ("Save some patience for yourself.", "Talk to yourself the way you'd talk to a friend trying something difficult."),
    ("Make one promise you can keep today.", "Choose something small enough for a busy day. Then follow through."),
    ("The first draft only has to exist.", "Write the rough version now. Give yourself something to improve later."),
    ("Pick one thing worth your full attention.", "Close the extra tabs for fifteen minutes and see how far you get."),
    ("You can change direction this morning.", "If your plan no longer fits, choose a better next step."),
    ("Be a beginner at something you love.", "Try the thing you keep saving videos about. Ten minutes is enough for day one."),
    ("A little courage can fit in a single message.", "Ask about that opportunity. Give the other person a chance to say yes."),
    ("Leave a little room for good surprises.", "Take a different route or ask someone what they're working on."),
    ("Someone deserves to hear what you appreciate.", "Tell a person exactly how they made your week easier."),
    ("Your pace belongs to you.", "Check today's progress against your own starting point."),
    ("One finished task can change the morning.", "Pick a loose end you can tie up in ten minutes."),
    ("Make it easy to begin again.", "Leave your book open at the next page or your shoes by the door."),
    ("The next page is yours to write.", "Give today a title. What would you like to remember about it tonight?"),
    ("You have permission to ask for help.", "Name the part that's confusing you. A clear question can save hours."),
    ("Practice the part you usually skip.", "Slow it down and try it twice. Notice what feels a little easier."),
    ("Make a little space for what matters.", "Move one low-priority task aside and give that time to something meaningful."),
    ("Show up for the future you're imagining.", "Put one specific action on today's calendar. Give it a start time."),
    ("There is time to start over today.", "A rough start can be followed by one good decision. Choose yours."),
    ("Notice the skill that used to feel impossible.", "Remember when you needed help with something you now do every day?"),
    ("Choose a goal you can see by sunset.", "Make it concrete. One page, one call or one small repair."),
    ("Bring your curiosity to the hard part.", "Ask what you could try differently this time."),
    ("Give your idea a chance outside your head.", "Sketch it on paper and show one person you trust."),
    ("Today's small kindness might stay with someone.", "Make room for someone, share your notes or send a word of encouragement."),
    ("Rest can be part of the plan.", "Leave a real break between two demanding tasks today."),
    ("A good habit can begin on an ordinary day.", "Attach a tiny action to something you already do every morning."),
    ("Choose the work you want to get better at.", "Spend a few minutes practising it before you check everyone else's progress."),
    ("You can be proud of an unfinished journey.", "Write down a small win you nearly overlooked."),
    ("A clear question is progress.", "Turn one worry into a question you can answer today."),
    ("Let the morning belong to you for a minute.", "Take a quiet moment to decide what deserves your energy."),
    ("You can do the next part imperfectly.", "Give yourself a short deadline for the first attempt. Improve it after."),
    ("Give someone else a good start.", "Share a useful tip with someone who's learning what you already know."),
    ("Build a day you can repeat.", "Pick a pace that still leaves you energy for tomorrow."),
    ("Keep a little time for your own dream.", "Book fifteen minutes with yourself. Use them to make something."),
)


def due(now, history, cron):
    morning = (cron == MORNING_CRON and now.hour < 12) if cron else 7 <= now.hour < 12
    return morning and history.get("morning_date") != now.date().isoformat()


def sunrise(day):
    # Procedural landscape. Vary the horizon, palette, reflections and birds each day.
    rng = random.Random(day)
    sky, dawn, ridge, water = rng.choice([
        ("#26335a", "#ffa66a", "#4d364c", "#23314e"),
        ("#183e56", "#ffca8a", "#255464", "#102f45"),
        ("#432d63", "#ff9478", "#533757", "#292340"),
        ("#293963", "#ffba99", "#474064", "#222445")])
    art = Image.new("RGB", (1080, 800))
    draw = ImageDraw.Draw(art)
    def mix(a,b,t):
        return tuple(round(x+(y-x)*t) for x,y in zip(bytes.fromhex(a[1:]),bytes.fromhex(b[1:])))
    for y in range(800):
        colour = mix(sky,dawn,y/429) if y<430 else mix(dawn,water,min(1,(y-430)/205)**0.55)
        draw.line((0,y,1080,y),fill=colour)
    x,y = rng.randint(420,800), rng.randint(215,284)
    for radius in range(161,90,-1):
        draw.ellipse((x-radius,y-radius,x+radius,y+radius),
                     outline=mix(sky,dawn,min(1,(y+161-radius)/400)))
    draw.ellipse((x-89,y-89,x+89,y+89),fill="#fff3c9")
    for layer in range(4):
        phase = rng.random()*6
        points = []
        for i in range(0,1085,4):
            h = 309+layer*35+35*math.sin(i/131+phase)+11*math.cos(i/51+phase)
            h += 42*math.exp(-((i-x)/190)**2)
            points.append((i,min(429,h+rng.uniform(-2,2))))
        draw.polygon([(0,430),*points,(1080,430)],fill=mix(dawn,ridge,.34+layer*.22))
    for _ in range(950):
        v = rng.randrange(432,655)
        u = rng.randrange(1080)
        lit = abs(u-x)<rng.uniform(8,40+(v-430)*.7)
        draw.line((u,v,u+rng.randrange(4,45),v),fill=mix(water,"#fff4bc",rng.uniform(.69,1) if lit else rng.uniform(.1,.42)),width=2)
    for _ in range(6):
        u,v = rng.randrange(160,392),rng.randrange(134,255)
        size = rng.randrange(7,20)
        draw.line([(u-size,v-4),(u-size/2,v-3),(u,v+2),(u+size/2,v-4),(u+size,v-6)],fill=water,width=3)
    return art


def create(now, stamp, core):
    day = now.date().toordinal()
    headline, prompt = MESSAGES[day % len(MESSAGES)]
    path = core.render_news_card(stamp,1,headline,sunrise(day),"MORNING")
    if not path:
        raise ValueError("Morning headline does not fit")
    return dict(index=1,engine="MORNING",category="MORNING",editorial_desk="MORNING",tag="MORNING",
                headline=headline,summary=prompt,caption=f"Good morning ☀️\n\n{headline}\n{prompt}\n\n{core.INSTAGRAM_HANDLE}",
                hashtags="#GoodMorning #DailyMotivation #StarBoy",format_hint="NEWS_CARD",
                image_path=path,image_url=f"{core.GITHUB_RAW_BASE}/{os.path.basename(path)}",
                source_url="",photo_source_url="",original_photo_url="",source_refs=[],
                image_rights_status="Original procedural illustration",verification_status="REVIEW_REQUIRED",
                status="PENDING",created_at=now.astimezone(timezone.utc).isoformat())
