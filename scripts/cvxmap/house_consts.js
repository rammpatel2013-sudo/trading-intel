/* house_consts.js - GENERATED from trading_intel/greeks/defs.py (D19) by scripts/cvxmap/gen_house_consts.py.
   Do not edit: change defs.py and re-run the generator. */
const HOUSE={
 "CHARM_UNIT_DAILY_DAYS": 1.0,
 "CHARM_UNIT_INTRADAY_MIN": 5.0,
 "CORR_HIGH_IS_RISK": true,
 "LAST_SMOOTH_FROM_MIN": 945,
 "LAST_SMOOTH_TO_MIN": 950,
 "MIN_PER_YEAR": 525600.0,
 "VANNA_UNIT_VOL_PTS": 1.0,
 "VAR_CLOCK": {
  "close_amp": 1.0,
  "close_tau": 45.0,
  "open_amp": 1.5,
  "open_min": 570,
  "open_tau": 30.0,
  "session_min": 390
 },
 "VAR_CLOCK_ON": {
  "main": true,
  "test": true
 }
};
function houseVarW(m){ const v=HOUSE.VAR_CLOCK; if(m<v.open_min) return 1; const x=Math.max(0,Math.min(v.session_min,m-v.open_min)); return 1+v.open_amp*Math.exp(-x/v.open_tau)+v.close_amp*Math.exp(-(v.session_min-x)/v.close_tau); }
