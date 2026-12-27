"""The fake AI service with hand-written answers for one fictional podcast, for looking at the screens."""
import re

import fake_ai
from fake_ai import app  # noqa: F401

B, P, M, F, A, I = ("Business & Entrepreneurship", "Psychology & Human Behavior", "Marketing & Growth", "Finance & Wealth",
                    "Artificial Intelligence & Technology", "Indian Jugaad & Practical Wisdom")
# minute, spoken words, title, idea, simple, why, example, apply, category, sub, tier, score
D = [
 (9, "We had forty features and nobody knew we existed, so the forty features were worth zero.", "A feature nobody hears about is worth nothing", "Early on, the limit is rarely the product. It is how many of the right people hear about it each week. Meera argues that a founder should be able to name one repeatable way of reaching customers before adding a second feature.", "Making something better doesn't help if no one sees it. Find the road to customers first, then improve what travels on it.", "Most early teams spend their scarcest months on the part that isn't holding them back.", "Her first billing app had forty features and eleven users. A stripped version shared in one traders' WhatsApp group reached three hundred shops in a month.", "Write down where your last ten users came from. If you can't, spend this week finding out before building anything.", B, "Distribution", "critical", 94),
 (21, "Ask what they did last Tuesday, not what they would do someday.", "Ask about last Tuesday, not someday", "People predict their own behaviour badly but describe recent events well. Questions about a specific past day bring out real problems, real spending and real workarounds.", "Don't ask 'would you use this?'. Ask 'what did you do the last time this happened?'", "It separates polite encouragement from evidence.", "A shop owner said he would love inventory software. When asked about last Tuesday, he had counted stock from memory and been happy with it.", "In your next customer call, replace every 'would you' with 'when did you last'.", B, "Customer discovery", "critical", 91),
 (34, "Failure is not what people fear, it is being seen failing.", "People fear being seen to fail more than failing", "Meera separates the cost of failure from the audience for it. Most of the experiments we avoid are cheap; the imagined spectators make them feel expensive.", "", "Once you notice that the audience is the problem, you can run the test without one.", "She launched her second product under a different name so that no one she knew would see it flop.", "Run one test this week that nobody will know about.", P, "Fear of failure", "high", 84),
 (52, "The price is a sentence about who you think you are.", "Your price tells customers who you think you are", "A low price is read as a claim about quality before anyone tries the product. Raising it changed who came, how they behaved and how much they complained.", "Cheap things get treated cheaply, and so do the people who sell them.", "Pricing is usually handled as arithmetic when it is really positioning.", "Moving from ₹199 to ₹999 a month lost a third of customers and removed nearly all of the support tickets.", "Quote your next new customer a price that is 30% higher and note exactly what they say.", B, "Pricing", "critical", 90),
 (68, "I kept a notebook of every excuse, and the same three came back every week.", "Your excuses repeat, so write them down", "Logging each reason for not doing the hard task shows that there are only two or three, recycled. A named excuse is easier to plan around than a vague feeling.", "", "", "Hers were 'I need more data', 'it's almost the weekend' and 'let me ask one more person'.", "", P, "Self-deception", "high", 76),
 (83, "Revenue is applause, cash is dinner.", "Growing revenue can still run you out of cash", "The business was growing 20% a month while its bank balance fell, because customers paid in sixty days and suppliers wanted money in seven. Growth made the gap wider.", "If you pay today and get paid in two months, every new order costs you money first.", "It explains how a company can look its healthiest just before it fails.", "They came within nine days of missing payroll in their best sales month.", "Calculate how many days pass between paying for something and being paid for it.", F, "Cash flow", "critical", 89),
 (97, "We offered five percent off for paying on the first, and the sixty days became nine.", "A small discount can buy back weeks of cash", "Offering 5% off for payment on the first of the month cut the average wait from sixty days to nine. It was cheaper than the loan they had been considering.", "", "", "The discount cost less in a year than two months of interest would have.", "Offer one slow-paying client a small discount for paying up front.", F, "Cash flow", "high", 83),
 (118, "Nobody shares a tool, they share the moment it made them look clever.", "People share what makes them look good", "Referrals rose when the app gave shopkeepers a daily sales card that they wanted to show off, not when it offered cashback for inviting friends.", "", "It shifts referral design from paying people to giving them something worth showing.", "The card with the day's sales was posted to WhatsApp status by one in six users.", "Find the one screen in your product that a user would proudly screenshot.", M, "Word of mouth", "high", 86),
 (139, "Automate the thing you have done by hand a hundred times, not the thing you imagine doing.", "Automate only what you've done by hand 100 times", "Manual work reveals the exceptions. Teams that automate a process they have never run by hand usually encode the wrong version of it.", "", "AI tools make building the wrong automation faster than ever.", "Their support bot worked only after she had personally answered two thousand messages.", "Pick a task you repeat weekly and write its steps, including the exceptions, before you automate it.", A, "Automation", "high", 82),
 (158, "He sold cold drinks from a washing machine drum because a fridge cost too much.", "Constraints show what a product really needs", "A drinks seller cooled bottles in a discarded washing machine drum packed with ice and cloth. Being unable to afford a fridge made him work out what customers actually needed, which was cold bottles, not refrigeration.", "", "", "The drum cost ₹400 and paid for itself in two days.", "Ask what you would build if your budget were a tenth of what it is.", I, "Frugal innovation", "high", 79),
 (181, "I stopped asking for feedback and started asking for the invoice.", "Payment is the only feedback that costs something", "Compliments are free, so they carry little information. A request for payment, even a small one, produces an honest answer within minutes.", "", "", "Nine of twelve enthusiastic testers disappeared when sent a ₹500 invoice. The other three are still customers.", "Ask your most enthusiastic tester to pay a small amount this week.", B, "Validation", "critical", 92),
 (204, "Decide on the day you are calm what you will do on the day you are not.", "Set your quitting rule before you start", "She wrote the conditions for shutting a project down on the day it began. When they were met eight months later, the decision took an afternoon and not a season.", "", "It protects you from sunk cost, at the only time you can see clearly.", "The rule was fewer than fifty paying shops by August. They had thirty-one.", "For your current project, write one number and one date that would make you stop.", P, "Decision making", "high", 87),
 (217, "Small towns trust the shopkeeper more than the advertisement.", "In small towns, borrow trust from the shopkeeper", "Advertising produced installs without use. Training one respected shopkeeper per market produced steady adoption, because neighbours asked him, not the company.", "", "", "One trader in Sangli brought in forty shops without being paid for it.", "", M, "Local trust", "interesting", 71),
 (225, "Read the contract yourself once, slowly, before the lawyer explains it.", "Read the contract yourself before the lawyer does", "Reading first gives you your own questions.", "", "", "", "", B, "Contracts", "supporting", 55),
]
FILL = ["So we went back to the office and looked at the numbers again that evening.", "And the team was small then, maybe six people around one table.",
        "I remember it was raining and the market was half empty.", "You have to picture the shop, it is about ten feet wide.",
        "My co-founder disagreed, and we argued about it for most of a week.", "Then somebody asked me the obvious question, and I had no answer."]


def transcript() -> str:
    from datetime import timedelta
    at = {d[0]: d[1] for d in D}
    out = []
    for m in range(0, 232):
        out.append(f"{timedelta(minutes=m)}\n{at.get(m, FILL[m % 6] + ' ' + FILL[(m + 2) % 6])}")
    return "\n".join(out)


def step(text, detail, area, n):
    return {"text": text, "detail": detail, "area": area, "insight": n}


def answer(name, body):
    lines = re.findall(r"^\[(\d+)\] \S+ (.*)$", body, re.M)
    if name == "Extraction":
        out = []
        for n, t in lines:
            for d in D:
                if d[1] in t:
                    out.append(dict(line=int(n), title=d[2], idea=d[3], simple=d[4], why=d[5], example=d[6], apply=d[7], quote=d[1],
                                    category=d[8], subcategory=d[9], tags=[d[9].lower()], tier=d[10], importance=d[11],
                                    usefulness=d[11] - 2, novelty=d[11] - 12))
        return {"insights": out}
    if name == "Ranking":
        return {"verdicts": [dict(id=i, duplicate_of=-1, tier=d[10], importance=d[11], usefulness=d[11] - 2, novelty=d[11] - 12,
                                  category=d[8], subcategory=d[9]) for i, d in enumerate(D)]}
    if name == "Synthesis":
        return dict(title="", speakers="Meera Kulkarni", about="A founder explains how she built a billing app for small-town shops, nearly ran out of cash while growing, and learned to test ideas with invoices rather than opinions.",
                    why="Most of the mistakes she describes are cheap to avoid once you can name them.",
                    takeaways=[dict(text=t, insight=i) for t, i in [("Find one repeatable way to reach customers before adding features.", 0), ("Ask people what they did, never what they would do.", 1), ("Price is a statement about quality, so test a higher one.", 3), ("Fast growth can empty your bank account when customers pay late.", 5), ("Ask for payment early. It is the only feedback that costs something.", 10)]],
                    gain="You can test an idea with real evidence in a week, without spending on a product first.", value_score=78,
                    value_reason="Specific numbers and real failures, though the last half hour adds little.",
                    summary="Meera Kulkarni spent two years building a billing app for small shops. The first version had forty features and almost no users; a stripped version passed around one traders' group did far better. She concludes that reaching people, not building, was the constraint.\n\nThe middle of the conversation covers money. Raising the price from ₹199 to ₹999 lost a third of customers but nearly ended support tickets. Fast growth then almost bankrupted the company, because customers paid in sixty days and suppliers wanted seven.\n\nShe closes with how she makes decisions: write the quitting rule on day one, and treat an invoice as the only honest feedback.",
                    frameworks=[dict(name="The last Tuesday interview", steps=["Pick one specific recent day", "Ask what happened, in order", "Ask what it cost them", "Ask what they tried instead"], insight=1)],
                    actions=[step("Write down where your last 10 viewers or users came from", "Message the ones you can't place and ask. Do it before you build or post anything new.", "Startups", 0), step("Send one enthusiastic tester a ₹500 invoice by Friday", "Say that it's for early access. Count a polite no as real data.", "Business", 10), step("Work out your gap between paying and being paid", "List the last 5 payments in and out with their dates.", "Personal finance", 5)],
                    start=step("Keep a one-line log of every excuse for a week", "Read it on Sunday and look for the two or three that repeat.", "Productivity", 4), stop=step("Stop asking friends whether they like your idea", "They will say yes. Ask strangers about last week instead.", "Startups", 1),
                    experiment=step("Quote the next 3 enquiries a price 30% higher", "Record each person's exact first words and whether they buy. Compare with the previous 3.", "Business", 3),
                    reflections=["Which project of yours has no quitting rule?", "What did you avoid this month because someone might see it?", "Whose trust are you borrowing, and do they know it?"])
    if name == "Study":
        ids = [int(x) for x in re.findall(r"^\[(\d+)\]", body, re.M)]
        q = {0: ("Why can forty good features be worth nothing to an early product?", "Because the limit is how many of the right people hear about it. Without a repeatable way to reach customers, improvements reach no one.")}
        return dict(cards=[dict(insight=i, front=q.get(i, (f"What is the reasoning behind “{D[i][2]}”?",))[0], back=q.get(i, ("", D[i][3].split(". ")[0] + "."))[1]) for i in ids],
                    questions=[dict(insight=i, kind="scenario", question="Twelve people have tested your app and all say that they love it. What tells you most about whether you have a business?", options=["Asking them to rate it out of ten", "Sending each a small invoice", "Asking if they'd recommend it", "Adding the features they mention"], answer=1, explanation="Praise is free. A request for payment gets an honest answer quickly.") for i in ids])
    return base(name, body)


base = fake_ai.answer
fake_ai.answer = answer
fake_ai.extraction = None
