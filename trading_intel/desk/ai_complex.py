"""AI-complex universe (2026-12-03) - TailThatWagsDog's NS-EDB-AI 20 segments, 99 names.

36 names are from his 12/02 page; the rest are our fill-ins for the part of his list he does not show.
Used by the nightly AI setup scan (``scheduler/jobs/ai_setups.py``).
"""

SEG: dict[str, list[str]] = {
 "AI Drug Discovery": ["TEM","RXRX","ABCL","ABSI","AZN","SDGR","MRK","LLY"],
 "Defense: AI Space": ["PL","RKLB"],
 "Defense: AI Software": ["BAH","PLTR","BBAI"],
 "Software": ["PANW","OKTA","DDOG","SNOW","G","CRWD","NOW","ZS","NET","MDB"],
 "Power & Grid": ["XEL","EOSE","BE","NEE","FCEL","VST","CEG","GEV","ETN"],
 "Defense: AI Majors": ["LHX","LMT","NOC","GD","RTX"],
 "Neoclouds": ["CRWV","NBIS"],
 "Space": ["ASTS","LUNR","RDW"],
 "BTC Miners": ["MARA","RIOT","CLSK","HUT","BITF"],
 "Quantum": ["IONQ","RGTI","QBTS","QUBT"],
 "Analog & Power Semis": ["ON","MPWR","TXN","ADI","NXPI","MCHP"],
 "Servers": ["SMCI","DELL","HPE"],
 "Rare Earths": ["USAR","MP"],
 "Optical & Networking": ["CSCO","COHR","ANET","CIEN","LITE","CRDO"],
 "AI Hosting": ["CORZ","IREN","CIFR","APLD","WULF"],
 "Compute Semis": ["NVDA","AMD","AVGO","ARM","MRVL","ALAB","TSM"],
 "Hyperscalers": ["AAPL","TSLA","MSFT","GOOGL","AMZN","META","ORCL"],
 "Semi Equipment": ["AMAT","LRCX","KLAC","ASML","TER"],
 "Defense: AI Drones": ["RCAT","KTOS","AVAV","ONDS"],
 "Compute Memory": ["MU","WDC","STX","SNDK"],
}

NAMES: list[str] = [s for v in SEG.values() for s in v]
SEGMENT_OF: dict[str, str] = {s: k for k, v in SEG.items() for s in v}
