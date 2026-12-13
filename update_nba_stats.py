#!/usr/bin/env python3
"""Build an NBA season snapshot from ESPN's public scoreboard and box scores."""
from __future__ import annotations
import argparse
import json
import logging
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

BASE_DIR=os.path.dirname(os.path.abspath(__file__))
DATA_PATH=os.path.join(BASE_DIR,"data","nba_stats.json")
LOG=logging.getLogger("nba_update")
BASE_URL="https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
STAT_KEYS=("prbh","iso","spotup","cut","offscreen")

def season_now():
    now=datetime.now(timezone.utc)
    y=now.year if now.month>=10 else now.year-1
    return f"{y}-{str(y+1)[2:]}"

def get_json(url, timeout):
    error=None
    for attempt in range(4):
        try:
            request=urllib.request.Request(
                url,headers={"User-Agent":"Mozilla/5.0 (compatible; NBAStatsDashboard/1.0)"}
            )
            with urllib.request.urlopen(request,timeout=timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            if exc.code < 500 and exc.code != 429:
                raise
            error=exc
        except (urllib.error.URLError,TimeoutError,json.JSONDecodeError) as exc:
            error=exc
        if attempt<3:
            wait=min(30,3*(2**attempt))
            LOG.warning("Request attempt %s/4 failed: %s; retrying in %ss",attempt+1,error,wait)
            time.sleep(wait)
    raise RuntimeError(f"ESPN request failed after 4 attempts: {error}")

def number(value):
    try:
        return float(value)
    except (TypeError,ValueError):
        return None

def made_attempted(value):
    match=re.fullmatch(r"\s*(\d+)\s*-\s*(\d+)\s*",str(value or ""))
    return (int(match.group(1)),int(match.group(2))) if match else (0,0)

def parse_game(summary, event, game_date):
    rows=[]
    for team in summary.get("boxscore",{}).get("players",[]):
        team_info=team.get("team",{})
        team_abbr=team_info.get("abbreviation","")
        for category in team.get("statistics",[]):
            labels=category.get("labels") or category.get("names") or []
            if not {"MIN","PTS","FG","FT","REB","AST"}.issubset(labels):
                continue
            for entry in category.get("athletes",[]):
                athlete=entry.get("athlete",{})
                if entry.get("didNotPlay") or not athlete.get("id"):
                    continue
                values=dict(zip(labels,entry.get("stats",[])))
                minutes=number(values.get("MIN"))
                points=number(values.get("PTS"))
                if minutes is None or minutes<=0 or points is None:
                    continue
                fgm,fga=made_attempted(values.get("FG"))
                ftm,fta=made_attempted(values.get("FT"))
                position=athlete.get("position") or {}
                if isinstance(position,dict):
                    position=position.get("abbreviation","")
                rows.append({
                    "id":str(athlete["id"]),
                    "name":str(athlete.get("displayName","")).strip(),
                    "team":team_info.get("displayName",team_abbr),
                    "teamAbbr":team_abbr,
                    "pos":position,
                    "date":game_date,
                    "gameId":str(event.get("id","")),
                    "min":minutes,
                    "pts":points,
                    "reb":number(values.get("REB")) or 0,
                    "ast":number(values.get("AST")) or 0,
                    "fgm":fgm,
                    "fga":fga,
                    "ftm":ftm,
                    "fta":fta,
                })
            break
    return rows

def fetch_season_games(season, timeout, pause):
    match=re.fullmatch(r"(\d{4})-(\d{2})",season)
    if not match or int(match.group(2)) != (int(match.group(1))+1)%100:
        raise ValueError(f"Invalid season format: {season}")
    start=date(int(match.group(1)),10,1)
    end=datetime.now(timezone.utc).date()
    if end<start:
        raise ValueError(f"Season {season} has not started yet")
    games=[]
    game_ids=set()
    day=start
    while day<=end:
        date_arg=day.strftime("%Y%m%d")
        url=f"{BASE_URL}/scoreboard?{urllib.parse.urlencode({'dates':date_arg,'limit':1000,'seasontype':2})}"
        scoreboard=get_json(url,timeout)
        if pause:
            time.sleep(pause)
        for event in scoreboard.get("events",[]):
            if not event.get("status",{}).get("type",{}).get("completed"):
                continue
            game_id=str(event.get("id",""))
            if not game_id or game_id in game_ids:
                continue
            summary=get_json(f"{BASE_URL}/summary?event={urllib.parse.quote(game_id)}",timeout)
            if pause:
                time.sleep(pause)
            rows=parse_game(summary,event,day.isoformat())
            if rows:
                games.extend(rows)
                game_ids.add(game_id)
        LOG.info("Scanned %s: %d completed games found",date_arg,len(game_ids))
        day+=timedelta(days=1)
    if not games:
        raise RuntimeError(f"No completed ESPN NBA games found for {season}")
    return games

def empty_period():
    return {
        "gp":0,"min":None,"pts":None,"reb":None,"ast":None,"ts":None,
        "playTypes":{k:{"ppp":None,"freq":None,"poss":None,"pts":None} for k in STAT_KEYS},
        "tracking":{"touches":None,"secPerTouch":None,"potentialAssists":None,
                    "milesOff":None,"contestedShots":None,"deflections":None},
        "advanced":{"catchShootPts":None,"diffFgPct":None,"ptsCreatedByAssist":None},
        "metrics":{"pci":None,"ogms":None,"dadr":None},
        "metricsPrev":{"pci":None,"ogms":None,"dadr":None},
    }

def build_period(games):
    if not games:
        return empty_period()
    count=len(games)
    points=sum(game["pts"] for game in games)
    fga=sum(game["fga"] for game in games)
    fta=sum(game["fta"] for game in games)
    denominator=2*(fga+0.44*fta)
    result=empty_period()
    result.update({
        "gp":count,
        "min":round(sum(game["min"] for game in games)/count,1),
        "pts":round(points/count,1),
        "reb":round(sum(game["reb"] for game in games)/count,1),
        "ast":round(sum(game["ast"] for game in games)/count,1),
        "ts":round(points/denominator,3) if denominator else None,
    })
    return result

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--season",default=season_now())
    ap.add_argument("--pause",type=float,default=0.1)
    ap.add_argument("--timeout",type=float,default=30)
    ap.add_argument("--top",type=int,default=400)
    ap.add_argument("--dry-run",action="store_true")
    args=ap.parse_args()
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    try:
        if args.pause<0 or args.timeout<=0 or args.top<=0:
            raise ValueError("--pause must be non-negative; --timeout and --top must be positive")
        games=fetch_season_games(args.season,args.timeout,args.pause)
        by_player={}
        for game in games:
            by_player.setdefault(game["id"],[]).append(game)
        if len(by_player)<50:
            raise RuntimeError(f"Only {len(by_player)} player records; refusing to publish")
        players=[]
        for pid,player_games in by_player.items():
            player_games.sort(key=lambda game:(game["date"],game["gameId"]))
            latest=player_games[-1]
            players.append({
                "id":int(pid) if pid.isdigit() else pid,
                "name":latest["name"],"team":latest["team"],
                "teamAbbr":latest["teamAbbr"],"pos":latest["pos"],
                "periods":{
                    "season":build_period(player_games),
                    "l10":build_period(player_games[-10:]),
                    "l5":build_period(player_games[-5:]),
                },
            })
        players.sort(key=lambda p:p["periods"]["season"]["min"] or 0,reverse=True)
        players=players[:args.top]
        now=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        doc={"meta":{"lastUpdated":now,"season":args.season,"source":"espn_api",
             "periods":["l5","l10","season"],
             "dataCoverage":{"baseStats":"ESPN public game box scores",
               "playTypes":"not_loaded","tracking":"not_loaded",
               "proprietaryMetrics":"not_calculated"},
             "leagueAverages":{"season":{"pci":None,"ogms":None,"dadr":None},
               "l10":{"pci":None,"ogms":None,"dadr":None},
               "l5":{"pci":None,"ogms":None,"dadr":None}}},
             "players":players}
        if len(players)<50: raise RuntimeError("Insufficient player records after validation")
        if args.dry_run:
            LOG.info("Dry run OK: %d ESPN NBA player records from %d games",len(players),len({g["gameId"] for g in games}))
            return 0
        os.makedirs(os.path.dirname(DATA_PATH),exist_ok=True)
        tmp=DATA_PATH+".tmp"
        with open(tmp,"w",encoding="utf-8") as f: json.dump(doc,f,ensure_ascii=False,indent=2)
        os.replace(tmp,DATA_PATH)
        LOG.info("Published %d ESPN NBA player records for %s",len(players),args.season)
        return 0
    except Exception as exc:
        LOG.exception("NBA data refresh failed; existing snapshot left untouched: %s",exc)
        return 1

if __name__=="__main__": sys.exit(main())
