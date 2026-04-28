"""Civil-day daylight durations from approximate solar coordinates."""
import argparse
import csv
import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


UTC = timezone.utc
HORIZON = math.sin(math.radians(-0.833))
DAY = timedelta(days=1)
LABELS = {
    "regular": "день и ночь",
    "light": "светло весь день",
    "dark": "солнце не восходит",
    "partial": "неполная пара",
    "skipped": "дата пропущена",
}


@dataclass
class SolarDay:
    day: date
    rises: list[datetime]
    sets: list[datetime]
    daylight: float
    duration: int
    state: str


def solar_terms(epoch):
    """Approximate apparent declination (rad) and equation of time (min).

    NOAA solar calculator / Meeus equations. Unix seconds are measured in UTC.
    """
    sin, cos, rad = math.sin, math.cos, math.radians
    t = (epoch / 86400 + 2440587.5 - 2451545) / 36525
    mean_long = rad((280.46646 + t * (36000.76983 + 0.0003032 * t)) % 360)
    anomaly = rad(357.52911 + t * (35999.05029 - 0.0001537 * t))
    eccentricity = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)
    center = rad(
        sin(anomaly) * (1.914602 - t * (0.004817 + 0.000014 * t))
        + sin(2 * anomaly) * (0.019993 - 0.000101 * t)
        + sin(3 * anomaly) * 0.000289
    )
    omega = rad(125.04 - 1934.136 * t)
    longitude = mean_long + center - rad(0.00569 + 0.00478 * sin(omega))
    obliquity = rad(23 + (26 + (21.448 - t * (46.815 + t * (0.00059 - 0.001813 * t))) / 60) / 60
                    + 0.00256 * cos(omega))
    declination = math.asin(sin(obliquity) * sin(longitude))
    y = math.tan(obliquity / 2) ** 2
    correction = (y * sin(2 * mean_long) - 2 * eccentricity * sin(anomaly)
                  + 4 * eccentricity * y * sin(anomaly) * cos(2 * mean_long)
                  - 0.5 * y * y * sin(4 * mean_long)
                  - 1.25 * eccentricity**2 * sin(2 * anomaly))
    return declination, 4 * math.degrees(correction)


def calculate(day, lat, lon, zone):
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("широта от −90 до 90, долгота от −180 до 180")
    if not 1900 <= day.year <= 2100:
        raise ValueError("поддерживаются 1900–2100 годы")
    start = int(datetime.combine(day, time.min, zone).timestamp())
    end = int(datetime.combine(day + DAY, time.min, zone).timestamp())
    if end <= start:
        return SolarDay(day, [], [], 0.0, 0, "skipped")
    slat = math.sin(math.radians(lat))
    clat = math.cos(math.radians(lat))

    def above(epoch):
        dec, correction = solar_terms(epoch)
        solar_minute = (epoch % 86400) / 60 + correction + 4 * lon
        angle = math.radians(solar_minute / 4 - 180)
        return slat * math.sin(dec) + clat * math.cos(dec) * math.cos(angle) >= HORIZON

    # Work in absolute time so DST folds and gaps never duplicate elapsed light.
    rises, sets = [], []
    daylight = 0.0
    left = start
    lit = above(start)
    light_start = start if lit else None
    while left < end:
        right = min(end, left + 120)
        next_lit = above(right)
        if next_lit != lit:
            lo, hi = left, right
            while hi - lo > 0.25:
                mid = (lo + hi) / 2
                if above(mid) == lit:
                    lo = mid
                else:
                    hi = mid
            cross = (lo + hi) / 2
            instant = datetime.fromtimestamp(cross, zone)
            if lit:
                daylight += cross - light_start
                sets.append(instant)
                light_start = None
            else:
                light_start = cross
                rises.append(instant)
        left, lit = right, next_lit
    if lit:
        daylight += end - light_start
    if not rises and not sets:
        state = "light" if lit else "dark"
    elif len(rises) == len(sets) == 1:
        state = "regular"
    else:
        state = "partial"
    return SolarDay(day, rises, sets, daylight, end - start, state)


def hhmm(seconds):
    minutes = round(seconds / 60)
    return f"{minutes // 60:02}:{minutes % 60:02}"


def times(events):
    return ", ".join(d.strftime("%H:%M") for d in events) or "—"


def write_csv(days, path):
    with path.open("w", encoding="utf-8", newline="") as stream:
        rows = csv.writer(stream, lineterminator="\n")
        rows.writerow(["date", "sunrise", "sunset", "daylight_s", "civil_day_s", "state"])
        for d in days:
            rows.writerow([d.day.isoformat(),
                           "|".join(t.isoformat(timespec="seconds") for t in d.rises),
                           "|".join(t.isoformat(timespec="seconds") for t in d.sets),
                           round(d.daylight), d.duration, d.state])


def render(days, lat, lon, zone):
    valid = [d for d in days if d.duration]
    if not valid:
        raise ValueError("для рисунка нужна хотя бы одна существующая дата")
    long = max(valid, key=lambda d: d.daylight)
    short = min(valid, key=lambda d: d.daylight)
    limit = max(24, math.ceil(long.daylight / 3600))
    begin, end = days[0].day, days[-1].day
    elements = [f"""<svg width="1050" height="530" viewBox="0 0 1050 530" xmlns="http://www.w3.org/2000/svg">
<title>Длина светового дня • {escape(zone.key)}</title>
<defs><linearGradient id="dawn" x2="0" y2="1">
<stop stop-color="#fee2a1"/><stop offset="1" stop-color="#f07c5a"/>
</linearGradient></defs>
<rect width="1050" height="530" rx="22" fill="#14253c"/>
<g font-family="sans-serif" font-size="17" fill="#d2dfef">
<text x="50" y="53" font-weight="bold" font-size="26" fill="#ffdc98">Световой день</text>
<text x="995" y="53" text-anchor="end">{lat:g}°, {lon:g}°   •   {escape(zone.key)}</text>
<text x="50" y="93">{begin:%d.%m.%Y} — {end:%d.%m.%Y}</text>
<text x="995" y="93" text-anchor="end">Длительность в часах</text>"""]
    width = 900 / len(days)
    for h in range(0, limit + 1, 6):
        y = 390 - 250 * h / limit
        elements.append(f'<text x="76" y="{y+6:.1f}" text-anchor="end">{h}</text>'
                        f'<path d="M95 {y:.1f}h900" stroke="#3b4f69"/>')
    # Bars for short ranges, continuous filled curve for a long calendar.
    if len(days) <= 60:
        for i, day in enumerate(days):
            height = 250 * day.daylight / (limit * 3600)
            x = 95 + width * (i + 0.15)
            elements.append(f'<rect x="{x:.2f}" y="{390-height:.2f}" width="{width*.7:.2f}" '
                            f'height="{height:.2f}" fill="url(#dawn)"/>')
    else:
        points = " ".join(f"{95+(i+.5)*width:.2f},{390-250*d.daylight/(limit*3600):.2f}"
                          for i, d in enumerate(days))
        elements.append(f'<polygon points="95,390 {points} 995,390" fill="url(#dawn)" opacity=".93"/>'
                        f'<polyline points="{points}" stroke="#ffdd89" fill="none" stroke-width="3"/>')
    tick_count = min(len(days), 8)
    for i in range(tick_count):
        idx = round(i * (len(days) - 1) / max(tick_count - 1, 1))
        x = 95 + (idx + .5) * width
        elements.append(f'<text x="{x:.2f}" y="425" text-anchor="middle">{days[idx].day:%d.%m}</text>')
    elements.append(f"""<path d="M50 451H995" stroke="#3b4f69"/>
<text x="50" y="495">Минимум    {short.day:%d.%m}   ·   {hhmm(short.daylight)}</text>
<text x="995" y="495" text-anchor="end">Максимум    {long.day:%d.%m}   ·   {hhmm(long.daylight)}</text>
</g></svg>""")
    return "\n".join(elements)


def main():
    parser = argparse.ArgumentParser(description="Восход, закат и длина светового дня")
    parser.add_argument("date", type=date.fromisoformat, help="первая дата YYYY-MM-DD")
    parser.add_argument("--lat", type=float, required=True, help="широта в градусах, север +")
    parser.add_argument("--lon", type=float, required=True, help="долгота в градусах, восток +")
    parser.add_argument("--zone", required=True, help="идентификатор IANA, например Asia/Almaty")
    parser.add_argument("--days", type=int, default=1, help="число дней, до 366")
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--svg", type=Path)
    args = parser.parse_args()
    try:
        if not 1 <= args.days <= 366:
            raise ValueError("количество дней должно быть от 1 до 366")
        if args.csv and args.svg and args.csv.resolve() == args.svg.resolve():
            raise ValueError("выберите разные пути для отчётов")
        zone = ZoneInfo(args.zone)
        days = [calculate(args.date + i * DAY, args.lat, args.lon, zone)
                for i in range(args.days)]
        graphic = render(days, args.lat, args.lon, zone) if args.svg else ""
        print(f"{zone.key} · {args.lat:g}°, {args.lon:g}°")
        print("Дата          Восход    Закат     Свет    Состояние")
        for d in days:
            print(f"{d.day}    {times(d.rises):8}  {times(d.sets):8}  "
                  f"{hhmm(d.daylight):6}  {LABELS[d.state]}")
        if args.csv:
            write_csv(days, args.csv)
        if args.svg:
            args.svg.write_text(graphic, encoding="utf-8")
    except ZoneInfoNotFoundError:
        parser.error("неизвестный часовой пояс или нет базы IANA на этой системе")
    except (OSError, ValueError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
