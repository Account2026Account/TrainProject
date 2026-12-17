import asyncio, math, random
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent
INDEX_FILE = BASE_DIR / "templates" / "index.html"

ROUTE_KM = 679.0
STATIONS = [("Москва", 0.0), ("Зеленоград", 37.0), ("Тверь", 166.0),
            ("Валдай", 322.0), ("Великий Новгород", 438.0), ("Санкт-Петербург", 679.0)]
BRIDGES_DEF = [
    (1, "М-014", 24, 42, 3.6), (2, "М-031", 55, 40, 3.5), (3, "М-117", 78, 38, 2.55),
    (4, "М-063", 104, 44, 3.8), (5, "М-131", 132, 40, 3.0), (6, "М-088", 161, 46, 3.9),
    (7, "М-102", 210, 37, 2.6), (8, "М-140", 258, 42, 3.4), (9, "М-155", 301, 40, 3.7),
    (10, "М-171", 344, 44, 3.3), (11, "М-189", 402, 38, 2.45), (12, "М-204", 455, 42, 3.6),
    (13, "М-221", 508, 40, 3.2), (14, "М-238", 555, 37, 2.7), (15, "М-250", 602, 44, 3.8),
    (16, "М-266", 648, 40, 3.5),
]
ZETA, STATIC_DEF = 0.035, 0.30
A_SERVICE, A_EMERGENCY, A_POWER, A_MAX = 0.55, 0.95, 22.0, 0.62
CAMBER = 1.15
SCENARIOS = {"normal", "resonance_warning", "resonance_critical", "occupancy", "power_failure",
             "link_failure", "maintenance", "blizzard", "heat", "frost", "intrusion"}
WEATHERS = {"clear", "snow", "blizzard", "rain", "storm", "hurricane"}
INTRUDERS = [("person", "Человек", 36.6), ("deer", "Лось", 38.2), ("dog", "Собака", 38.6)]
STATION_ZONE, RADIO_CALL, RADIO_MARGIN = 0.25, 60.0, 4.0


def clampf(v, a, b): return max(a, min(b, v))
def clock(t):
    s = int(8 * 3600 + t)
    return f"{s // 3600 % 24:02d}:{s // 60 % 60:02d}:{s % 60:02d}"
def idle_radio():
    return {"phase": "idle", "kind": "bridge", "bridge": None, "name": "", "km": 0.,
            "t_left": 0., "lines": [], "outcome": None, "safe": 0,
            "need": 0., "arrival": 9999., "limit": 9999.}


class Bridge:
    def __init__(self, d):
        self.id, self.name, self.km, self.span, self.f0_base = d
        self.health, self.override, self.inspect_t = 1.0, None, 0.0
        self.eta, self.amp, self.amp_pred, self.energy, self.status = 0., .3, .3, 8., "NORMAL"
        self.incident, self.inzone, self.radio_done, self.forced = False, False, False, False
        self.pass_through, self.emerg_seen = False, False
        self.fv, self.vref = 0., 0.

    @property
    def f0(self): return self.override if self.override else self.f0_base * (0.75 + 0.25 * self.health)
    @property
    def vcr(self): return self.f0 * self.span * 3.6


class Engine:
    def __init__(self):
        self.clients, self.logq, self.logv, self._lid = set(), deque(maxlen=120), 0, 0
        self.phase, self.mission, self.slowmo = "idle", {}, True
        self.reset_world()
        self.log("info", "ВСМ-679: пульт готов. При аварийных колебаниях согласие машиниста = полная остановка ДО сооружения.")

    def reset_world(self):
        self.t = 0.; self.dist = 0.; self.speed = 0.; self.target = 0.
        self.throttle = 0.; self.brake = "off"; self.cars = 8; self.autopilot = False
        self.timescale = 2; self.pre_ts = None; self.paused = False
        self.weather = "clear"; self.temp = -5.; self.tod = 13.
        self.traction_ok = True; self.ups = 100.; self.link_main = True; self.link_res = False
        self.link_timer = 0.; self.kluby = "ARMED"; self.scenario = "normal"
        self.bridges = [Bridge(d) for d in BRIDGES_DEF]
        self.ghost = None; self.ghost_t = 0.; self.block_km = None; self.maint_km = None
        self.dwell = 0.; self.dwell_st = None; self.ack_id = None; self.alarms = []
        self.status = "NORMAL"; self.signal = "green"; self.incidents = 0
        self.fired = set(); self.prev_dist = 0.; self.eff_target = 0.; self.rail_temp = -5.
        self.focus_id = None; self.driver_safe = None
        self.intr = {"active": False, "kind": "person", "label": "Человек", "temp": 36.6, "km": 0.,
                     "detected": False, "confirmed": False, "cleared": False, "stage": "idle",
                     "range": 3.0, "conf": 0.}
        self.radio = idle_radio()

    def log(self, sev, msg):
        self._lid += 1
        self.logq.append({"id": self._lid, "t": clock(self.t), "sev": sev, "msg": msg})
        self.logv += 1

    def say(self, who, text):
        self.radio["lines"].append({"who": who, "t": clock(self.t), "text": text})
        self.radio["lines"] = self.radio["lines"][-10:]
        self.log("info" if who == "sys" else ("warn" if who == "disp" else "ok"),
                 ("Диспетчер: " if who == "disp" else "Машинист: " if who == "drv" else "") + text)

    def halfzone(self): return max(0.05, 0.062 * self.timescale)
    def window(self): return max(1.2, 1.05 * self.timescale)
    def bf(self):
        return 0.85 if self.weather in ("blizzard", "hurricane", "storm") else 0.93 if self.weather == "rain" else 1.0
    def brake_dist(self):
        v = self.speed / 3.6
        return v * v / (2 * A_EMERGENCY * self.bf())
    def km_per_real(self): return self.speed / 3600 * self.timescale
    def arrival_real(self, d):
        v = self.km_per_real()
        return d / v if v > 1e-6 else 9999.
    def stop_need_real(self):
        v = self.km_per_real()
        return (self.brake_dist() / 1000) / v if v > 1e-6 else 0.
    def radio_limit(self, d):
        return max(0., self.arrival_real(d) - self.stop_need_real() - RADIO_MARGIN)
    def lead_km(self):
        return clampf(self.brake_dist() / 1000 * 2.2 + self.km_per_real() * 30 + 2.0, 3.0, 60.0)
    def tta_real(self, d): return self.arrival_real(d)

    def command(self, cmd, v=None):
        if cmd == "target": self.target = clampf(float(v), 0, 400)
        elif cmd == "target_delta": self.target = clampf(self.target + float(v), 0, 400)
        elif cmd == "pause":
            self.paused = not self.paused
            self.log("info", "Пауза: время остановлено для оценки обстановки." if self.paused else "Симуляция продолжена.")
        elif cmd == "slowmo": self.slowmo = not self.slowmo
        elif cmd == "emergency":
            self.brake = "emergency"; self.target = 0.; self.kluby = "CMD"
            self.log("emerg", f"Экстренное торможение 0,95 м/с². Путь {self.brake_dist()/1000:.2f} км.")
            if self.radio["phase"] in ("call", "driver"):
                self.radio["phase"] = "resolved"; self.radio["outcome"] = "Экстренная остановка"
        elif cmd == "service":
            self.brake = "service"; self.target = 0.; self.log("warn", "Служебное торможение 0,55 м/с².")
        elif cmd == "release":
            if self.speed < 5:
                self.brake = "off"; self.kluby = "ARMED"; self.driver_safe = None
                self.log("ok", "Тормоза отпущены, КЛУБ-У взведён.")
            else: self.log("warn", "Отпуск тормозов запрещён до полной остановки.")
        elif cmd == "radio_ack": self.radio_ack()
        elif cmd == "radio_stop": self.radio_stop()
        elif cmd == "radio_continue": self.radio_continue()
        elif cmd == "intr_confirm": self.intr_confirm()
        elif cmd == "intr_clear": self.intr_clear()
        elif cmd == "ir_range": self.intr["range"] = clampf(float(v), 1.5, 6.0)
        elif cmd == "scenario": self.set_scenario(v)
        elif cmd == "coupling":
            self.cars = 16 if self.cars == 8 else 8
            self.log("info", f"СМЕ: составность {self.cars} вагонов.")
        elif cmd == "autopilot":
            self.autopilot = not self.autopilot
            self.log("info", f"Автоведение {'включено' if self.autopilot else 'выключено'}.")
        elif cmd == "timescale": self.timescale = int(v); self.pre_ts = None
        elif cmd == "weather":
            if v in WEATHERS:
                self.weather = v
                self.log("info", "Метео: " + {"clear": "ясно", "snow": "снег", "blizzard": "метель",
                                             "rain": "дождь", "storm": "гроза", "hurricane": "ураган"}[v])
        elif cmd == "temp": self.temp = clampf(float(v), -50, 50)
        elif cmd == "tod": self.tod = float(v) % 24
        elif cmd == "power_restore":
            self.traction_ok = True; self.ups = min(100., self.ups + 40)
            self.log("ok", "Тяговая подстанция восстановлена, 25 кВ AC в норме.")
        elif cmd == "ack":
            self.ack_id = self.alarms[0]["id"] if self.alarms else None
            self.log("info", "Тревога квитирована диспетчером.")
        elif cmd == "inspect":
            b = next((b for b in self.bridges if b.id == int(v)), None)
            if b and b.inspect_t <= 0:
                b.inspect_t = 40.; b.radio_done = False; b.forced = False; b.override = None
                b.pass_through = False; b.emerg_seen = False
                self.log("info", f"{b.name}: инструментальное обследование пролётного строения.")
        elif cmd == "mission_start":
            self.reset_world(); self.dist = self.prev_dist = 37.; self.phase = "run"; self.t = 0.
            self.mission = {"t": 0., "sched": 39 * 60, "inc": 0, "comfort": 100., "warn_t": 0.,
                            "result": None, "stars": 0}
            self.log("ok", "РЕЙС начат: Зеленоград → Тверь, 129 км, расписание 39:00.")
        elif cmd in ("mission_reset", "reset_all"):
            self.phase = "idle"; self.mission = {}; self.reset_world()
            self.log("info", "Свободный режим, полигон сброшен.")

    # ---------- радио ----------
    def radio_ack(self):
        r = self.radio
        if r["phase"] != "call": return
        r["phase"] = "driver"
        if r["kind"] == "bridge_pass":
            r["outcome"] = None
            r["phase"] = "resolved"; r["outcome"] = "Проезд пролёта под контролем машиниста"
            self.say("drv", "Понял, прохожу пролёт без резких изменений скорости.")
            self.say("sys", "Контроль амплитуды ведётся до выхода с пролёта.")
            return
        # Согласие машиниста при АВАРИЙНЫХ колебаниях или сигнатуре = ПОЛНАЯ остановка до препятствия.
        self.driver_safe = 0.; self.target = 0.; self.brake = "service"; r["safe"] = 0
        if r["kind"] == "intr":
            self.intr["confirmed"] = True
            self.say("drv", "Принял. Тепловая сигнатура на пути — полная остановка ДО зоны, объект не тревожим.")
        else:
            self.say("drv", f"Принял. Колебания аварийные — полная остановка ДО {r['name']}, на пролёт не выхожу.")
        self.say("sys", f"Служебное торможение 0,55 м/с² до полной остановки, путь {self.brake_dist()/1000:.2f} км.")

    def radio_stop(self):
        r = self.radio
        if r["kind"] == "bridge_pass":
            self.log("warn", "Остановка на пролёте запрещена: состав продолжает проезд сооружения.")
            return
        if r["phase"] not in ("call", "driver"): return
        r["phase"] = "resolved"; r["outcome"] = "Экстренная остановка диспетчером"
        self.say("disp", f"ЭВС360-001, экстренная остановка. {'Зона ИК-контроля' if r['kind']=='intr' else 'Сооружение ' + r['name']}. Подтверждаю передачу.")
        self.say("sys", f"КЛУБ-У: команда принята. Замедление 0,95 м/с², путь {self.brake_dist()/1000:.2f} км.")
        self.brake = "emergency"; self.target = 0.; self.kluby = "CMD"; self.driver_safe = None
        if r["kind"] == "intr": self.intr["confirmed"] = True

    def radio_continue(self):
        r = self.radio
        if r["phase"] != "call": return
        r["phase"] = "resolved"
        if r["kind"] == "intr":
            r["outcome"] = "Сигнатура признана ложной"
            self.say("disp", "Сигнатура ложная, полоса отвода свободна. Следуйте с установленной скоростью.")
            self.intr_clear()
        elif r["kind"] == "bridge_pass":
            r["outcome"] = "Проезд пролёта подтверждён"
            self.say("drv", "Прохожу пролёт, держу скорость.")
        else:
            r["outcome"] = "Проезд под ответственность диспетчера"
            self.say("disp", "Проезд под ответственность диспетчера. Обследование после проезда обязательно.")
            self.say("drv", "Понял, следую с контролем показателей.")
        self.ack_id = self.alarms[0]["id"] if self.alarms else None

    def hazard_distance(self):
        r = self.radio
        if r["kind"] == "intr": return self.intr["km"] - self.dist
        b = next((x for x in self.bridges if x.id == r["bridge"]), None)
        return (b.km - self.dist) if b else 9999.

    def radio_tick(self, dt_real):
        r = self.radio
        if r["phase"] == "call":
            d = self.hazard_distance()
            need, arr = self.stop_need_real(), self.arrival_real(d)
            limit = self.radio_limit(d) if r["kind"] != "bridge_pass" else RADIO_CALL
            r["need"], r["arrival"], r["limit"] = need, arr, limit
            r["t_left"] = max(0., min(r["t_left"] - dt_real, limit))
            if r["t_left"] <= 0:
                r["phase"] = "auto"
                if r["kind"] == "bridge_pass":
                    self.say("sys", "Ответ не получен: состав продолжает проезд пролёта под автоматическим контролем амплитуды.")
                else:
                    if arr - need < RADIO_MARGIN + 1:
                        self.say("sys", f"Запас времени исчерпан: до препятствия {arr:.0f} с, на торможение нужно {need:.0f} с.")
                        self.say("disp", "Ждать больше нельзя. Передаю команду экстренного торможения по защищённому каналу.")
                    else:
                        self.say("sys", "Ответ машиниста не получен за 60 с.")
                        self.say("disp", "Машинист не отвечает. Передаю команду экстренного торможения по защищённому каналу.")
                    self.say("sys", "КЛУБ-У: команда принята бортовой системой.")
                    self.brake = "emergency"; self.target = 0.; self.kluby = "CMD"
                    self.incident("Нет ответа машиниста — экстренная остановка решением диспетчера.")
        elif r["phase"] == "driver":
            if self.driver_safe is not None and self.speed <= self.driver_safe + 1:
                self.brake = "off" if self.driver_safe > 0 else "service"
                r["phase"] = "resolved"
                if r["kind"] == "intr":
                    r["outcome"] = "Остановка перед зоной ИК-контроля"
                    self.say("drv", "Остановился перед зоной. Наблюдаю полосу отвода.")
                    self.say("sys", "Сигнатура покинула путь. Движение разрешено после отпуска тормозов.")
                    self.intr["cleared"] = True; self.intr["stage"] = "ok"
                elif self.driver_safe == 0:
                    r["outcome"] = "Полная остановка до сооружения"
                    self.say("drv", f"Стою перед {r['name']}. На пролёт не выходил.")
                    self.say("sys", "Движение разрешается после обследования сооружения и команды диспетчера.")
                    self.log("warn", f"{r['name']}: состав остановлен до пролёта. Назначено обследование.")
                else:
                    r["outcome"] = "Машинист снизил скорость"
                    self.say("drv", f"Скорость {self.speed:.0f} км/ч, вне резонансной зоны.")
                    self.say("sys", "Показатели в норме, движение разрешено.")
                self.driver_safe = None
        elif r["phase"] == "auto" and self.speed < 1 and r["kind"] != "bridge_pass":
            r["phase"] = "resolved"; r["outcome"] = "Остановка выполнена"
            self.say("sys", "Поезд остановлен. Назначено обследование.")
            if r["kind"] == "intr": self.intr["cleared"] = True
        if r["phase"] == "resolved" and self.pre_ts:
            self.timescale = self.pre_ts; self.pre_ts = None

    def start_radio(self, kind, name, km, safe=0, bridge=None, d=9999.):
        if self.slowmo and self.timescale > 1:
            self.pre_ts = self.timescale; self.timescale = 1
        limit = self.radio_limit(d) if kind != "bridge_pass" else RADIO_CALL
        self.radio = {"phase": "call", "kind": kind, "bridge": bridge, "name": name, "km": km,
                      "t_left": min(RADIO_CALL, limit), "lines": [], "outcome": None, "safe": safe,
                      "need": self.stop_need_real(), "arrival": self.arrival_real(d), "limit": limit}

    # ---------- ИК ----------
    def intr_confirm(self):
        i = self.intr
        if not i["active"] or i["cleared"]: return
        i["confirmed"] = True; i["stage"] = "ok"
        self.log("ok", f"ИК-контур: сигнатура классифицирована — {i['label'].lower()}, {i['temp']:.1f} °C, км {i['km']:.2f}.")
        self.target = 0.; self.brake = "service"; self.driver_safe = 0.
        if self.radio["phase"] == "call":
            self.radio["phase"] = "driver"
            self.say("drv", "Подтверждаю тепловую сигнатуру на пути. Торможу до остановки.")

    def intr_clear(self):
        i = self.intr
        i["cleared"] = True; i["stage"] = "cleared"; i["active"] = False
        self.log("ok", "ИК-контур: сигнатура снята. Полоса отвода свободна, ограничения сняты.")
        if self.scenario == "intrusion": self.scenario = "normal"

    def intr_tick(self, dt):
        i = self.intr
        if not i["active"] or i["cleared"]: return
        d = i["km"] - self.dist
        i["conf"] = clampf(1 - d / max(i["range"], .1), 0, 1)
        if d < i["range"] and not i["detected"]:
            i["detected"] = True; i["stage"] = "warn"
            self.log("warn", f"ИК-контур охраны: тепловая сигнатура в полосе отвода, км {i['km']:.2f}. "
                             f"Классификация: {i['label'].lower()}, {i['temp']:.1f} °C.")
            if self.radio["phase"] == "idle":
                self.start_radio("intr", "ИК-зона", i["km"], 0, None, d)
                self.say("disp", f"ЭВС360-001, диспетчер ВСМ-679. ИК-контур зафиксировал живое существо на пути, км {i['km']:.2f}. "
                                 f"До зоны {d:.1f} км. Подтвердите приём.")
                self.say("sys", "Канал защищён. Ожидание ответа ограничено тормозным путём.")
        if i["detected"] and d < i["range"] * .5 and i["stage"] == "warn":
            i["stage"] = "emerg"
            self.log("emerg", f"Сближение с зоной ИК-контроля: {d:.2f} км. Требуется остановка до въезда в зону.")
        if d <= 0 and not i["confirmed"]:
            self.incident("Проезд зоны ИК-контроля с неподтверждённой сигнатурой без остановки.")
            i["cleared"] = True; i["active"] = False; i["stage"] = "cleared"
            if self.scenario == "intrusion": self.scenario = "normal"
        if i["confirmed"] and self.speed < 1 and d > 0:
            i["cleared"] = True; i["stage"] = "ok"
            self.log("ok", "Объект покинул путь. Полоса отвода свободна.")

    def set_scenario(self, name):
        if name not in SCENARIOS: return
        self.scenario = name
        self.radio = idle_radio()
        self.pre_ts = None; self.driver_safe = None
        for b in self.bridges:
            b.override = None; b.forced = False; b.radio_done = False
            b.pass_through = False; b.emerg_seen = False
        self.ghost = None; self.block_km = None; self.maint_km = None
        if name != "intrusion":
            self.intr = {"active": False, "kind": "person", "label": "Человек", "temp": 36.6, "km": 0.,
                         "detected": False, "confirmed": False, "cleared": False, "stage": "idle",
                         "range": self.intr.get("range", 3.0), "conf": 0.}
        if name == "normal":
            self.traction_ok = True; self.link_main = True; self.link_res = False
            if self.weather in ("blizzard", "hurricane", "storm"): self.weather = "snow" if self.temp < 0 else "rain"
            self.log("ok", "Штатный режим: все системы в норме.")
        elif name in ("resonance_warning", "resonance_critical"):
            b = self.next_bridge()
            if b:
                vref = max(self.speed, 330.)
                b.override = (vref / 3.6 / b.span) / (0.87 if name == "resonance_warning" else 1.0)
                b.forced = True; b.vref = vref
                self.log("warn" if name == "resonance_warning" else "emerg",
                         f"{b.name}: жёсткость опор снижена, f0 → {b.override:.2f} Гц. "
                         f"Прогноз при {vref:.0f} км/ч: " +
                         ("предупредительный режим." if name == "resonance_warning" else "резонанс первой формы."))
        elif name == "occupancy":
            self.ghost = self.dist + max(6., self.brake_dist() / 1000 * 1.6)
            self.ghost_t = 0.; self.block_km = self.ghost - max(1.5, self.brake_dist() / 1000 * .5)
            self.log("warn", f"ACS2000: блок-участок у км {self.block_km:.1f} ЗАНЯТ.")
        elif name == "power_failure":
            self.traction_ok = False; self.log("emerg", "Отказ тяговой подстанции. Автоматика на ИБП.")
        elif name == "link_failure":
            self.link_main = False; self.link_res = False; self.link_timer = 8.
            self.log("emerg", "Потеря связи с критичным оборудованием (основной канал).")
        elif name == "maintenance":
            b = self.next_bridge(); self.maint_km = b.km if b else self.dist + 3
            self.log("info", f"Технологическое окно у км {self.maint_km:.1f}: синие индикаторы, 80 км/ч.")
        elif name == "blizzard":
            self.weather = "blizzard"; self.temp = -22
            self.log("warn", "Метель −22 °C: сцепление ↓, тормозной путь +15 %.")
        elif name == "heat":
            self.temp = 45; self.weather = "clear"; self.log("warn", "Жара +45 °C: температура рельса ≈ +59 °C.")
        elif name == "frost":
            self.temp = -48; self.weather = "snow"; self.log("warn", "Мороз −48 °C: обледенение контактной сети.")
        elif name == "intrusion":
            k, label, temp = random.choice(INTRUDERS)
            rng = max(2.0, self.brake_dist() / 1000 * 1.7)
            self.intr = {"active": True, "kind": k, "label": label, "temp": temp,
                         "km": self.dist + rng * 1.2, "detected": False, "confirmed": False,
                         "cleared": False, "stage": "idle", "range": rng, "conf": 0.}
            self.log("info", f"Сценарий: объект в полосе отвода на км {self.intr['km']:.2f}. "
                             f"ИК-контур обнаружит его на дистанции {rng:.1f} км.")

    def next_bridge(self):
        ahead = [b for b in self.bridges if b.km > self.dist + 0.02]
        return min(ahead, key=lambda b: b.km) if ahead else min(self.bridges, key=lambda b: abs(b.km - self.dist))

    def incident(self, msg):
        self.incidents += 1
        if self.phase == "run": self.mission["inc"] += 1
        self.log("emerg", "ИНЦИДЕНТ: " + msg)

    def tick(self, dt_real=0.1):
        if self.paused: return self.snapshot()
        dt = dt_real * self.timescale
        self.t += dt
        if self.phase == "run": self.mission["t"] += dt
        self.prev_dist = self.dist
        self.rail_temp = self.temp + (14 if self.weather == "clear" and self.temp > 10 else 2)
        self.radio_tick(dt_real); self.intr_tick(dt)

        if not self.link_main and not self.link_res:
            self.link_timer -= dt
            if self.link_timer <= 0:
                self.link_res = True; self.log("ok", "Резервирование: переход на резервный канал связи.")
        if not self.traction_ok:
            self.ups = max(0., self.ups - dt * (100. / 1800.))
            if self.ups <= 0 and self.brake != "emergency":
                self.brake = "emergency"; self.target = 0; self.incident("ИБП разряжен — автостоп.")
        else: self.ups = min(100., self.ups + dt * .05)

        hz, win, lead = self.halfzone(), self.window(), self.lead_km()
        self.eff_target = self.target
        if self.autopilot:
            lim = self.target
            for b in self.bridges:
                d = b.km - self.dist
                if 0 < d < lead and not b.pass_through: lim = min(lim, .78 * b.f0 * b.span * 3.6)
            if self.block_km and self.block_km > self.dist:
                lim = 0 if self.block_km - self.dist < self.brake_dist() / 1000 * 1.25 else min(lim, 160)
            if self.intr["active"] and self.intr["detected"]:
                d = self.intr["km"] - self.dist
                lim = 0 if d < self.brake_dist() / 1000 * 1.2 else min(lim, 120)
            if self.maint_km and abs(self.maint_km - self.dist) < hz * 2.5: lim = min(lim, 78)
            if self.scenario == "heat": lim = min(lim, 320)
            if self.phase == "run" and 0 < 166. - self.dist < self.brake_dist() / 1000 * 1.2: lim = 0
            self.eff_target = max(0, lim)

        bf = self.bf(); v = self.speed / 3.6
        if self.brake == "emergency":
            self.speed = max(0., self.speed - A_EMERGENCY * bf * 3.6 * dt); self.throttle = 0.
        elif self.brake == "service":
            self.speed = max(0., self.speed - A_SERVICE * bf * 3.6 * dt); self.throttle = 0.
            if self.driver_safe is not None and self.driver_safe > 0 and self.speed <= self.driver_safe: self.brake = "off"
        elif not self.traction_ok:
            self.speed = max(0., self.speed - (0.05 + 0.00035 * v * v) * 3.6 * dt); self.throttle = 0.
        elif self.speed < self.eff_target:
            a = min(A_MAX, A_POWER / max(v, 4.))
            want = clampf((self.eff_target - self.speed) / 12 + .1, 0, 1)
            self.throttle += (want - self.throttle) * min(1., dt * .8)
            self.speed = min(self.eff_target, self.speed + a * self.throttle * 3.6 * dt)
        else:
            self.throttle += (0. - self.throttle) * min(1., dt * 1.2)
            self.speed = max(self.eff_target, self.speed - A_SERVICE * .8 * bf * 3.6 * dt)
        if self.brake == "off" and self.speed < .3 and self.eff_target == 0: self.speed = 0.

        self.dist += self.speed / 3600. * dt
        if self.dist >= ROUTE_KM and self.phase != "run":
            self.dist = self.prev_dist = 0.
            for b in self.bridges: b.incident = False; b.radio_done = False
            self.log("info", "Санкт-Петербург: оборот состава.")

        if self.speed > 402 and self.brake != "emergency":
            self.brake = "emergency"; self.target = 0; self.kluby = "AUTOSTOP"
            self.incident("Превышение конструкционной скорости 400 км/ч — автостоп КЛУБ-У.")
        if self.block_km and self.prev_dist < self.block_km <= self.dist and self.brake != "emergency":
            self.brake = "emergency"; self.target = 0; self.kluby = "AUTOSTOP"
            self.incident("Проследование запрещающего сигнала — автостоп КЛУБ-У.")

        if self.ghost is not None:
            self.ghost_t += dt
            if self.ghost_t > 60: self.ghost += min(320, (self.ghost_t - 60) * .8) / 3600 * dt
            if self.ghost - self.dist > max(12., lead):
                self.ghost = None; self.block_km = None
                if self.scenario == "occupancy": self.scenario = "normal"
                self.log("ok", "Счёт осей: блок-участок освободился.")

        worst, self.alarms, focus, fsev = "NORMAL", [], None, -1
        for b in self.bridges:
            if b.inspect_t > 0:
                b.inspect_t -= dt
                if b.inspect_t <= 0:
                    b.health = 1.; b.override = None; b.incident = False; b.radio_done = False
                    b.forced = False; b.pass_through = False; b.emerg_seen = False
                    self.log("ok", f"{b.name}: обследование завершено, допуск подтверждён.")
            d = b.km - self.dist
            b.inzone = abs(d) < hz
            if b.forced and d < -hz:
                b.forced = False; b.override = None
                self.log("info", f"{b.name}: сооружение пройдено, сценарный режим снят.")
            if b.pass_through and d < -hz:
                b.pass_through = False; b.emerg_seen = False
                self.log("ok", f"{b.name}: пролёт пройден. Назначено визуальное и инструментальное обследование.")
            vref = b.vref if (b.forced and self.speed < b.vref) else self.speed
            b.fv = (vref / 3.6) / b.span
            b.eta = b.fv / b.f0 if b.f0 > 0 else 0
            b.energy = 8 + 45 * math.exp(-((b.eta - 1) / .13) ** 2)
            den = math.sqrt((1 - b.eta ** 2) ** 2 + (2 * ZETA * b.eta) ** 2)
            full = min(9., STATIC_DEF / max(den, .02))
            b.amp_pred = full if vref > 5 else .30
            prox = clampf(1 - d / max(lead, .001), 0, 1) ** 1.4 if d > 0 else (1. if b.inzone else 0.)
            b.amp = (full + random.uniform(0, .06)) if (b.inzone and self.speed > 5 and b.inspect_t <= 0) \
                else .30 + (full - .30) * prox * .5 + random.uniform(0, .03)
            st = "NORMAL"
            in_range = (d > -hz) if b.forced else (-hz < d < lead)
            if b.inspect_t > 0: st = "MAINT"
            elif vref > 5 and in_range:
                if .90 <= b.eta <= 1.10 or b.energy > 25 or (b.inzone and b.amp > 3.): st = "EMERG"
                elif .85 <= b.eta < .90 or 1.10 < b.eta <= 1.15 or b.energy > 15 or (b.inzone and b.amp > 1.5): st = "WARN"
            if st == "EMERG" and not b.emerg_seen:
                b.emerg_seen = True
                if b.inzone and not b.pass_through:
                    b.pass_through = True
                    self.log("warn", f"{b.name}: колебания зафиксированы на занятом пролёте. "
                                     f"Остановка на мосту запрещена — состав продолжает проезд, скорость не снижать.")
            elif st != "EMERG":
                b.emerg_seen = False
            b.status = st
            sev = 3 if st == "EMERG" else 2 if st == "WARN" else 1 if st == "MAINT" else 0
            if b.forced and sev > 0: sev += 4
            if d > -hz and (sev > fsev or (sev == fsev and (focus is None or d < focus.km - self.dist))):
                focus, fsev = b, sev
            if st == "EMERG": worst = "EMERG"
            elif st == "WARN" and worst == "NORMAL": worst = "WARN"
            if self.prev_dist < b.km <= self.dist:
                if st == "EMERG" and not b.incident and not b.pass_through:
                    b.incident = True; b.health = max(.4, b.health - .25)
                    self.incident(f"Проезд {b.name} в аварийном режиме (a={b.amp:.1f} мм, η={b.eta:.2f}).")
                elif st == "WARN": self.log("warn", f"{b.name} пройден в предупредительном режиме.")
                else: self.log("ok", f"{b.name} пройден штатно (a={b.amp:.2f} мм).")
            if d > -hz and st in ("EMERG", "WARN") and (b.forced or d < lead):
                self.alarms.append({"id": f"br{b.id}{st}", "sev": "emerg" if st == "EMERG" else "warn",
                                    "msg": f"{b.name}: a={b.amp_pred:.1f} мм, η={b.eta:.2f}"
                                           + (" — решение диспетчера." if st == "EMERG" else " — приближение к резонансу.")})
        self.focus_id = focus.id if focus else self.next_bridge().id

        if self.radio["phase"] == "idle" and focus is not None:
            d = focus.km - self.dist
            if focus.status == "EMERG" and d > hz and (focus.forced or not focus.radio_done):
                focus.radio_done = True
                if focus.pass_through:
                    self.start_radio("bridge_pass", focus.name, focus.km, 0, focus.id, d)
                    self.say("disp", f"ЭВС360-001, {focus.name}: аварийные колебания, состав уже на пролёте. "
                                     f"Остановка на мосту запрещена. Подтвердите проезд без резких изменений скорости.")
                    self.say("sys", "Амплитуда контролируется до выхода с пролёта. После — обследование сооружения.")
                else:
                    self.start_radio("bridge", focus.name, focus.km, 0, focus.id, d)
                    self.say("disp", f"ЭВС360-001, диспетчер ВСМ-679. Сооружение {focus.name}, км {focus.km:.0f}. "
                                     f"Аварийный уровень колебаний: a={focus.amp_pred:.1f} мм, η={focus.eta:.2f}. "
                                     f"До въезда {d:.1f} км. Подтвердите приём.")
                    self.say("sys", "Без ответа система остановит поезд ДО сооружения; согласие машиниста — полная остановка.")

        if focus is not None and focus.status == "EMERG" and not focus.pass_through:
            d = focus.km - self.dist
            r = self.radio
            driver_in_control = (r["kind"] == "bridge" and r["phase"] in ("driver", "resolved"))
            if 0 < d <= self.brake_dist() / 1000 * 1.02 and not driver_in_control and r["phase"] in ("idle", "call"):
                self.brake = "emergency"; self.target = 0.; self.kluby = "CMD"
                if r["phase"] == "call":
                    r["phase"] = "resolved"; r["outcome"] = "Автоматическая остановка до сооружения"
                    self.say("sys", "Тормозной путь исчерпан: команда экстренного торможения передана автоматически.")
                self.log("emerg", f"Безопасность: экстренное торможение, остановка ДО {focus.name} "
                                  f"({d:.2f} км, путь {(self.brake_dist()/1000):.2f} км).")

        if self.intr["active"] and self.intr["detected"] and not self.intr["cleared"]:
            d = self.intr["km"] - self.dist
            self.alarms.append({"id": "intr", "sev": "emerg" if self.intr["stage"] == "emerg" else "warn",
                                "msg": f"ИК-контур: {self.intr['label'].lower()} на пути, {d:.2f} км."})
        if not self.traction_ok:
            self.alarms.append({"id": "pwr", "sev": "emerg" if self.ups < 30 else "warn",
                                "msg": f"Тяговая сеть обесточена, ИБП {self.ups:.0f} %."})
        if not self.link_main and not self.link_res:
            self.alarms.append({"id": "lnk", "sev": "emerg", "msg": "Потеря связи с критичным оборудованием."})
        if self.rail_temp > 58:
            self.alarms.append({"id": "rail", "sev": "warn", "msg": f"Температура рельса {self.rail_temp:.0f} °C."})
        if self.temp < -42:
            self.alarms.append({"id": "ice", "sev": "warn", "msg": f"{self.temp:.0f} °C: обледенение контактной сети."})

        if self.maint_km and abs(self.maint_km - self.dist) < hz * 2: self.status = "MAINT"; self.signal = "blue"
        elif worst == "EMERG" or any(a["sev"] == "emerg" for a in self.alarms) or self.brake == "emergency":
            self.status = "EMERG"; self.signal = "red"
        elif worst == "WARN" or self.alarms or self.block_km: self.status = "WARN"; self.signal = "yellow"
        else: self.status = "NORMAL"; self.signal = "green"
        if self.block_km and self.block_km > self.dist: self.signal = "red"
        if self.status in ("WARN", "EMERG") and self.phase == "run":
            self.mission["warn_t"] += dt
            self.mission["comfort"] = max(0, 100 * (1 - self.mission["warn_t"] / max(1, self.mission["t"])))

        self.dwell = max(0., self.dwell - dt)
        for name, km in STATIONS:
            if self.prev_dist < km <= self.dist and km > 0:
                if self.speed < 8:
                    self.dwell = 20; self.dwell_st = name
                    self.log("ok", f"{name}: остановка, открытие дверей.")
                else: self.log("info", f"Проследование станции {name} без остановки.")

        if self.phase == "run":
            m = self.mission
            def fire(key, fn):
                if key not in self.fired and self.dist >= key: self.fired.add(key); fn()
            fire(56, lambda: self.log("warn", "Диспетчер: М-117 (км 78), f0=2,55 Гц, Vкр≈349. Ограничение 280 км/ч заранее."))
            fire(88, lambda: self.set_scenario("occupancy"))
            fire(112, lambda: (setattr(self, "weather", "blizzard"), setattr(self, "temp", -22),
                               self.log("warn", "Метео: метель, видимость 400 м.")))
            if self.dist > 166.4:
                self.phase = "fail"; m["result"] = "Проскок платформы Тверь"; self.log("emerg", "РЕЙС ПРЕРВАН: проскок станции.")
            elif m["inc"] >= 3:
                self.phase = "fail"; m["result"] = "Три инцидента безопасности"; self.log("emerg", "РЕЙС ПРЕРВАН: лимит инцидентов.")
            elif abs(self.dist - 166.) <= STATION_ZONE and self.speed < 8:
                self.phase = "done"; stars = 1
                if m["inc"] <= 1 and m["comfort"] > 80: stars = 2
                if m["inc"] == 0 and m["comfort"] > 92 and m["t"] <= m["sched"] * 1.1: stars = 3
                m["stars"] = stars; m["result"] = "Прибытие в Тверь"
                self.log("ok", f"РЕЙС ЗАВЕРШЁН: {m['t']/60:.1f} мин, инцидентов {m['inc']}, комфорт {m['comfort']:.0f} %.")
        return self.snapshot()

    def snapshot(self):
        win, hz, lead = self.window(), self.halfzone(), self.lead_km()
        near = []
        for b in self.bridges:
            d = b.km - self.dist
            if -hz * 2.6 < d < max(win, lead, 16. if b.forced else 0):
                near.append({"id": b.id, "name": b.name, "km": b.km, "d": round(d, 4), "span": b.span,
                             "f0": round(b.f0, 2), "vcr": round(b.vcr), "eta": round(b.eta, 3),
                             "amp": round(b.amp, 2), "pred": round(b.amp_pred, 2), "forced": b.forced,
                             "pass": b.pass_through,
                             "energy": round(b.energy, 1), "status": b.status, "health": round(b.health, 2),
                             "inspect": b.inspect_t > 0, "inzone": b.inzone, "tta": round(self.tta_real(d), 1),
                             "fv": round(b.fv, 2)})
        nb = self.next_bridge()
        ns = next(((n, k) for n, k in STATIONS if k > self.dist + .02), STATIONS[-1])
        sig = []
        if self.block_km and -.2 < self.block_km - self.dist < win: sig.append({"km": round(self.block_km, 3), "aspect": "red"})
        if self.maint_km and -.2 < self.maint_km - self.dist < win: sig.append({"km": round(self.maint_km - hz * 1.6, 3), "aspect": "blue"})
        kv = "0 кВ" if not self.traction_ok else ("3 кВ DC" if (self.dist < 15 or self.dist > 664) else "25 кВ AC · 2×25")
        i = dict(self.intr); i["d"] = round(i["km"] - self.dist, 4)
        i["arrival"] = round(self.arrival_real(i["d"]), 1); i["need"] = round(self.stop_need_real(), 1)
        return {"clock": clock(self.t), "speed": round(self.speed, 1), "target": self.target,
                "eff_target": round(self.eff_target, 1), "throttle": round(self.throttle, 2),
                "dist": round(self.dist, 4), "brake": self.brake, "cars": self.cars, "autopilot": self.autopilot,
                "timescale": self.timescale, "paused": self.paused, "slowmo": self.slowmo,
                "weather": self.weather, "temp": self.temp, "tod": self.tod, "rail_temp": round(self.rail_temp),
                "traction_ok": self.traction_ok, "kv": kv, "ups": round(self.ups, 1),
                "link_main": self.link_main, "link_res": self.link_res, "kluby": self.kluby,
                "scenario": self.scenario, "status": self.status, "signal": self.signal,
                "bridges": near, "halfzone": hz, "window": win, "lead": round(lead, 2), "focus": self.focus_id,
                "camber": CAMBER, "radio": self.radio, "intr": i,
                "accel": round(min(A_MAX, A_POWER / max(self.speed / 3.6, 4.)), 2),
                "next_bridge": {"name": nb.name, "km": nb.km, "vcr": round(nb.vcr), "d": round(nb.km - self.dist, 2)},
                "next_station": {"name": ns[0], "km": ns[1], "d": round(ns[1] - self.dist, 2)},
                "stations_near": [{"name": n, "km": k} for n, k in STATIONS if -.6 < k - self.dist < win],
                "signals": sig, "ghost": round(self.ghost, 4) if self.ghost is not None else None,
                "maint_km": self.maint_km, "brake_dist": round(self.brake_dist()),
                "dwell": self.dwell > 0, "alarms": self.alarms,
                "acked": self.ack_id == (self.alarms[0]["id"] if self.alarms else None),
                "phase": self.phase, "mission": self.mission, "incidents": self.incidents,
                "logv": self.logv, "log": list(self.logq)[-16:],
                "route_bridges": [{"km": b.km, "vcr": round(b.vcr)} for b in self.bridges]}


engine = Engine()


async def engine_loop():
    while True:
        snap = engine.tick(.1)
        for ws in list(engine.clients):
            try: await ws.send_json(snap)
            except Exception: engine.clients.discard(ws)
        await asyncio.sleep(.1)


@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(engine_loop())
    yield
    task.cancel()


app = FastAPI(title="ВСМ-679 · 3D диспетчерский пульт", lifespan=lifespan)


class Cmd(BaseModel):
    cmd: str
    value: float | str | int | None = None


@app.get("/", response_class=HTMLResponse)
async def index():
    try:
        html = INDEX_FILE.read_text(encoding="utf-8")
    except FileNotFoundError:
        return HTMLResponse("<meta charset='utf-8'><h2>templates/index.html не найден</h2>", status_code=500)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return Response(status_code=204)


@app.post("/api/command")
async def command(c: Cmd):
    engine.command(c.cmd, c.value)
    return {"ok": True}


@app.get("/api/passport/{pid}")
async def passport(pid: int):
    r = random.Random(pid)
    mo, dy, km = r.randint(9, 12), r.randint(1, 28), round(r.uniform(0, 679), 3)
    hist = [{"date": f"2026-{mo:02d}-{dy:02d}", "ev": "Приёмка ОТК, роботизированная линия №2, Великий Новгород"},
            {"date": f"2026-{min(12,mo+1):02d}-{r.randint(1,28):02d}", "ev": f"Укладка на км {km:.3f}, геометрия ±0,4 мм"}]
    if r.random() > .5: hist.append({"date": "2026-12-08", "ev": "Плановый осмотр: замечаний нет"})
    return JSONResponse({"id": f"НГП-4.0-{pid:05d}", "plant": "НПСГК · Великий Новгород",
                         "made": f"2026-{mo:02d}-{dy:02d}", "size": "5330 × 2500 × 200 мм",
                         "rail": "Р65", "gauge": "1520 мм", "tolerance": "±0,5 мм",
                         "life": "≥ 50 лет без капремонта", "temp": "−50…+50 °C", "km": km,
                         "layer": "Интегрированный упругий полимерный слой", "history": hist})


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept(); engine.clients.add(ws)
    try:
        while True: await ws.receive_text()
    except WebSocketDisconnect: pass
    finally: engine.clients.discard(ws)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)