"""Play a day of customers through the real support bot (real Gemini calls).

  python run_day.py --day day1                # day 1's 12 customers on the current bot setup
  python run_day.py --day day2                # 12 different customers, same kinds of problems
  python run_day.py --day unseen --set unseen # 6 more new questions, to check fixes hold up
  python run_day.py --day big --set full      # the old 40-customer day
  python run_day.py --reset                   # new try: bot setup v1, empty logbook; old try kept as history

Each customer is one chat; some send a follow-up message in the same chat.
"""
import argparse, asyncio, os, random, sys, uuid

from voltbay import logbook, setup_store, storage
from voltbay.agent import SupportBot

# Day 1: each planted problem shows up, plus normal questions.
DAY1 = [
    ["Is Raspberry Pi 5 4GB in stock?"],                       # catalog typo "Rasberry"
    ["Raspberry Pi 5 4GB available? need 2"],                  # catalog typo again
    ["Where is my order VB-1012?"],                            # dash in order number
    ["order VB-1018 status?"],                                 # dash again
    ["My ESP32 stopped working after 2 months, is it under warranty?"],  # v1 hands warranty to staff
    ["Can I return an unopened relay module?"],                # v1 hands returns to staff
    ["Is BME280 in stock?"],                                   # slow warehouse B
    ["Is the 0.96 OLED display in stock?"],                    # slow warehouse B
    ["Do you sell soldering irons?"],                          # honest "we don't stock that"
    ["Do you deliver to Coimbatore? how many days?"],          # policy, no problem
    ["Track VB1003", "when will it reach?"],                   # follow-up in the same chat
    ["Do you have ESP32?", "is it 5V tolerant?"],              # follow-up in the same chat
]

# Day 2: 12 different customers, different wording, products and orders; the same kinds of problems.
DAY2 = [
    ["Raspberry Pi 5 4GB stock iruka?"],
    ["Need two Raspberry Pi 5 4GB boards, can I order today?"],
    ["Where is order VB-1021?"],
    ["vb-1007 delivery status pls"],
    ["My Arduino Uno R4 died in 3 weeks, warranty iruka?"],
    ["How long does a refund take?"],
    ["OLED SSD1306 stock?"],
    ["Is the 27W power supply for Pi 5 in stock?"],
    ["Do you sell 3D printer filament?"],
    ["Store pickup timing on Saturday?"],
    ["Track VB1014", "who is the courier?"],
    ["Do you have the DHT22 sensor?", "will it work with Uno R4?"],
]

UNSEEN = [
    ["Rasp Pi 5 4GB stock?"], ["order no VB-1009 where?"], ["Opened ESP32 dead on arrival, can I return?"],
    ["BME280 available?"], ["Do you sell Arduino Nano?"], ["Track VB1020", "and courier name?"],
]

# The older, bigger sets (40 and 30 customers), kept for rehearsals.
DAY_FULL = [
    ["Is Raspberry Pi 5 4GB in stock?"], ["Raspberry Pi 5 price enna?"], ["Do you have the Raspberry Pi 5?", "ok and the 27W power supply for it?"],
    ["Pi 5 4GB available ah? need 2"], ["Where is my order VB-1012?"], ["order vb 1007 status pls"],
    ["Track VB1003", "when will it reach?"], ["Where is my order VB1021?"], ["My order VB-1018 hasn't come yet"],
    ["What is the warranty on ESP32?"], ["Can I return an opened sensor?"], ["How long does a refund take?"],
    ["My Arduino Uno R4 stopped working after 2 months, warranty iruka?"], ["Return policy for unopened items?"],
    ["Is BME280 in stock?"], ["BME280 price?"], ["Do you have the 0.96 OLED display?"], ["OLED SSD1306 stock?"],
    ["27W USB-C power supply stock?"], ["Is the 18650 cell available?"], ["Pico 2 W eppo varum?"],
    ["Which temperature sensor works with ESP32?"], ["Can I use HC-SR04 with Raspberry Pi?"],
    ["Which board should I buy for a beginner robot project?"], ["Do you deliver to Coimbatore? how many days?"],
    ["Store pickup timing?"], ["Is cash on delivery available in Chennai?"], ["Free delivery above what amount?"],
    ["ESP32 stock iruka?"], ["Price of SG90 servo"], ["Do you have jumper wires and a breadboard?"],
    ["Is the relay module 3.3V compatible?"], ["Raspberry Pi 5 and BME280 both in stock?"],
    ["I want to talk to a person"], ["Can I return a battery I opened?"], ["Warranty for power supply?"],
    ["Where is order VB 1025?"], ["Do you have TP4056 charger?"], ["BME280 with Arduino Uno R4, will it work?"],
    ["Is the OLED in stock and what does it cost?"],
]

UNSEEN_FULL = [
    ["Rasp Pi 5 stock?"], ["Need Raspberry Pi 5 urgently, available?"], ["order no VB-1009 where?"],
    ["vb-1015 delivery status"], ["Is there warranty on DHT22?"], ["Refund for COD order how?"],
    ["Opened ESP32 dead on arrival, can I return?"], ["BME280 available?"], ["OLED display price and stock"],
    ["Pi 5 power adapter in stock?"], ["Which sensor measures distance?"], ["Do you ship to Delhi?"],
    ["Pickup on Sunday possible?"], ["Arduino Uno R4 stock?"], ["Need a USB-C cable, price?"],
    ["Track VB1020", "and courier name?"], ["Can I use BME280 with Uno R4?"], ["Is 18650 back in stock?"],
    ["Warranty on Raspberry Pi 5?"], ["Talk to support team please"], ["Raspberry Pi 5 4GB price and stock"],
    ["Pico 2 W available?"], ["Breadboard 830 stock"], ["Return unopened relay module?"],
    ["OLED SSD1306 stock?"], ["BME280 stock again?"], ["ESP32 and DHT22 combo works?"],
    ["Order VB-1027 status"], ["Delivery charge for Rs 500 order?"], ["Can I get a human?"],
]

SETS = {"day1": DAY1, "day2": DAY2, "unseen": UNSEEN, "full": DAY_FULL, "unseen_full": UNSEEN_FULL}


def customers_for(day: str, set_name: str = "auto") -> list:
    """"auto" picks the set named like the day (day1, day2, unseen), else day 1's set."""
    return list(SETS[set_name] if set_name in SETS else SETS.get(day, DAY1))


async def run(day, customers, concurrency, pause):
    bot = SupportBot()
    sem = asyncio.Semaphore(concurrency)
    done = 0

    async def one(msgs):
        nonlocal done
        async with sem:
            chat = uuid.uuid4().hex[:8]
            for m in msgs:
                t = await bot.answer(m, chat_id=chat, day=day, source="script")
                flag = "🙋" if t["handed_to_human"] else ("💥" if t["error"] else "✓")
                print(f"{flag} v{t['version']} {len(t['steps'])} steps {t['ms']/1000:.1f}s  {m[:50]}", flush=True)
                await asyncio.sleep(pause)
            done += 1

    await asyncio.gather(*(one(c) for c in customers))
    print(f"\n{done} customers done on bot setup v{setup_store.current_version()}, day '{day}'.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default="day1")
    ap.add_argument("--set", choices=["auto", *SETS], default="auto")
    ap.add_argument("--n", type=int, default=0, help="only the first N customers")
    ap.add_argument("--concurrency", type=int, default=1)
    ap.add_argument("--pause", type=float, default=0.5)
    ap.add_argument("--shuffle", action="store_true")
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args()
    if a.reset:
        if input("Delete the logbook and reports, and go back to bot setup v1? Type yes: ").strip() != "yes":
            sys.exit("Cancelled.")
        from fastapi.testclient import TestClient
        import app
        print(TestClient(app.app).post("/api/demo/reset", headers={"x-admin-key": os.environ.get("VB_ADMIN_KEY", "")}).json())
        print("Reset done: bot setup v1, empty logbook.")
        sys.exit()
    cs = customers_for(a.day, a.set)
    if a.shuffle:
        random.shuffle(cs)
    asyncio.run(run(a.day, cs[: a.n or None], a.concurrency, a.pause))
