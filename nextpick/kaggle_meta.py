"""Read competition metadata via the official SDK in an isolated process."""
from datetime import date
import json,sys


def pages(api,slug):
    docs={x.name.lower():str(x.content or "") for x in api.competition_list_pages(slug)}
    keys=[("description",370),("timeline",360),("rules",420),("evaluation",230),("code requirements",120)]
    return {"evidence":"\n".join(k+": "+docs[k][:n] for k,n in keys if docs.get(k)),
            "rules_read":bool(docs.get("rules"))}


def listing(api):
    for x in api.competitions_list(sort_by="recentlyCreated",page_size=40).competitions:
        url=str(x.ref)
        if not url.startswith("https://www.kaggle.com/competitions/") or not x.deadline:
            continue
        row=dict(title=x.title,url=url,kind="contest",source="Kaggle",date=str(date.today()),
                 deadline=str(x.deadline)[:10],deadline_full=str(x.deadline)[:16]+" UTC",
                 entry=str(x.new_entrant_deadline or "")[:10],organizer=x.organization_name or x.host_name,
                 participants=x.team_count or 0,team_limit=x.max_team_size,
                 text=" ".join(str(v or "") for v in ("Kaggle",x.category,x.description,x.evaluation_metric)))
        yield row


if __name__=="__main__":
    from kaggle.api.kaggle_api_extended import KaggleApi
    api=KaggleApi()
    api.authenticate()
    data=pages(api,sys.argv[1]) if len(sys.argv)>1 else list(listing(api))
    print("NEXT_DATA="+json.dumps(data,ensure_ascii=True))
