"""Reshape UCI Online Retail II into a star schema, compute measures and reconciliation, export compact JSON for the page."""
import json, sys, numpy as np, pandas as pd

SRC = sys.argv[1]; OUT = sys.argv[2]
raw = pd.concat(pd.read_excel(SRC, sheet_name=None, dtype={'Invoice': str, 'StockCode': str}).values(), ignore_index=True)
raw.columns = ['invoice', 'sku', 'desc', 'qty', 'date', 'price', 'customer', 'country']
raw['sku'] = raw['sku'].astype(str).str.strip().str.upper()
raw['amount'] = raw['qty'] * raw['price']
raw['month'] = raw['date'].dt.strftime('%Y-%m')
raw['is_return'] = raw['invoice'].str.startswith('C')
raw['channel'] = np.where(raw['customer'].notna(), 'Account', 'Guest')
N_RAW = len(raw)

# ---- exclusion rules (documented on the page) ----
NONMERCH = {'POST', 'DOT', 'M', 'BANK CHARGES', 'AMAZONFEE', 'ADJUST', 'ADJUST2', 'C2', 'D', 'CRUK', 'PADS', 'S', 'B', 'TEST001', 'TEST002', 'SP1002'}
is_nonmerch = raw['sku'].isin(NONMERCH) | raw['sku'].str.startswith('GIFT_')
is_badprice = (~is_nonmerch) & (raw['price'] <= 0)
raw['bucket'] = np.select([is_nonmerch, is_badprice], ['nonmerch', 'badprice'], 'model')

m = raw[raw.bucket == 'model'].copy()

# ---- dimensions ----
desc_mode = m.groupby('sku')['desc'].agg(lambda s: s.dropna().mode().iat[0] if s.dropna().size else '(no description)')
med_price = m[~m.is_return].groupby('sku')['price'].median()
dim_product = pd.DataFrame({'sku': desc_mode.index, 'desc': desc_mode.values})
dim_product['unit_cost'] = dim_product['sku'].map(med_price).fillna(m.groupby('sku')['price'].median()) * 0.60
COST = dim_product.set_index('sku')['unit_cost']

# naive product dimension: distinct (sku, desc) -> duplicate keys
naive = m[['sku', 'desc']].drop_duplicates()
dup_keys = int((naive.groupby('sku').size() > 1).sum())

# ---- fact measures (line level) ----
FULFIL = 0.30   # GBP per sales line (assumption)
m['gross'] = np.where(~m.is_return, m.amount, 0.0)
m['returns'] = np.where(m.is_return, -m.amount, 0.0)
m['cogs'] = m['qty'] * m['sku'].map(COST)
m['fulfil'] = np.where(~m.is_return, FULFIL, 0.0)
m['lines'] = 1

def measures(df):
    g, r, c, f = df.gross.sum(), df.returns.sum(), df.cogs.sum(), df.fulfil.sum()
    return dict(gross=g, returns=r, net=g - r, cogs=c, fulfil=f, cm=g - r - c - f)

# ---- browser fact: month x country x sku x channel (top SKUs/countries, rest bucketed) ----
net_by_sku = (m.gross - m.returns).groupby(m.sku).sum().sort_values(ascending=False)
TOP_SKU = list(net_by_sku.index[:60])
net_by_cty = (m.gross - m.returns).groupby(m.country).sum().sort_values(ascending=False)
TOP_CTY = list(net_by_cty.index[:12])
m['sku_b'] = np.where(m.sku.isin(TOP_SKU), m.sku, 'OTHER')
m['cty_b'] = np.where(m.country.isin(TOP_CTY), m.country, 'Other countries')
months = sorted(m.month.unique()); ctys = TOP_CTY + ['Other countries']; skus = TOP_SKU + ['OTHER']; chans = ['Account', 'Guest']
agg = m.groupby(['month', 'cty_b', 'sku_b', 'channel'])[['gross', 'returns', 'cogs', 'fulfil', 'qty', 'lines']].sum().reset_index()
fact = [[months.index(r.month), ctys.index(r.cty_b), skus.index(r.sku_b), chans.index(r.channel),
         round(r.gross, 4), round(r.returns, 4), round(r.cogs, 2), round(r.fulfil, 2), int(r.qty)] for r in agg.itertuples()]

# ---- independent raw check grid: month x country x channel straight from raw rows ----
raw['cty_b'] = np.where(raw.country.isin(TOP_CTY), raw.country, 'Other countries')
rg = raw.assign(net_amt=raw.amount).groupby(['month', 'cty_b', 'channel', 'bucket'])['net_amt'].sum().unstack('bucket', fill_value=0).reset_index()
for b in ['model', 'nonmerch', 'badprice']:
    if b not in rg: rg[b] = 0.0
rawgrid = [[months.index(r.month), ctys.index(r.cty_b), chans.index(r.channel), round(r.model + r.nonmerch + r.badprice, 4), round(r.nonmerch, 4), round(r.badprice, 4)] for r in rg.itertuples()]

# ---- static reconciliation at every level ----
def recon(level, keyfn_raw, keyfn_model, keys):
    rows = []
    rawnet = raw[raw.bucket == 'model'].groupby(keyfn_raw(raw[raw.bucket == 'model']))['amount'].sum()
    mod = (m.gross - m.returns).groupby(keyfn_model(m)).sum()
    for k in keys:
        a, b = float(rawnet.get(k, 0)), float(mod.get(k, 0))
        rows.append([str(k), round(a, 2), round(b, 2), round(b - a, 2)])
    return {'level': level, 'rows': rows}
R = []
R.append(recon('Total', lambda d: pd.Series('All', index=d.index), lambda d: pd.Series('All', index=d.index), ['All']))
R.append(recon('Year', lambda d: d.date.dt.year, lambda d: d.date.dt.year, sorted(m.date.dt.year.unique())))
R.append(recon('Country', lambda d: d.country, lambda d: d.country, list(net_by_cty.index)))
R.append(recon('Channel', lambda d: d.channel, lambda d: d.channel, chans))
R.append(recon('SKU (top 15)', lambda d: d.sku, lambda d: d.sku, TOP_SKU[:15]))
R.append(recon('Month', lambda d: d.month, lambda d: d.month, months))

# raw buckets total
tot_raw = raw.amount.sum(); tot_nm = raw[raw.bucket == 'nonmerch'].amount.sum(); tot_bp = raw[raw.bucket == 'badprice'].amount.sum()
mt = measures(m)
# naive join inflation
naive_join = m.merge(naive, on='sku', how='left', suffixes=('', '_dim'))
naive_net = (naive_join.gross - naive_join.returns).sum()

# ---- ratio pitfall: sum of row-level CM% vs total CM% ----
by_cty = m.groupby('country').apply(lambda d: pd.Series(measures(d)))
avg_of_ratios = float((by_cty.cm / by_cty.net).replace([np.inf, -np.inf], np.nan).mean())

out = dict(
  months=months, ctys=ctys, skus=skus, skudesc={s: (desc_mode.get(s, 'All other SKUs') if s != 'OTHER' else 'All other SKUs') for s in skus}, chans=chans,
  fact=fact, rawgrid=rawgrid, recon=R,
  totals=dict(raw_rows=N_RAW, model_rows=int(len(m)), raw_amount=round(tot_raw, 2), nonmerch=round(tot_nm, 2), badprice=round(tot_bp, 2),
              n_nonmerch=int((raw.bucket == 'nonmerch').sum()), n_badprice=int((raw.bucket == 'badprice').sum()),
              **{k: round(v, 2) for k, v in mt.items()}, dims=dict(product=int(len(dim_product)), country=int(m.country.nunique()), customer=int(m.customer.nunique()), dates=int(m.date.dt.date.nunique()))),
  naive=dict(dup_keys=dup_keys, naive_rows=int(len(naive)), true_rows=int(len(dim_product)), naive_net=round(naive_net, 2), true_net=round(mt['net'], 2)),
  ratio=dict(avg_of_country_ratios=round(avg_of_ratios, 4), total_ratio=round(mt['cm'] / mt['net'], 4)),
  assumptions=dict(cost_pct=0.60, fulfil=FULFIL),
)
json.dump(out, open(OUT, 'w'), separators=(',', ':'))
print('raw rows', N_RAW, 'model rows', len(m), 'fact rows', len(fact), 'rawgrid', len(rawgrid))
print('totals', {k: out['totals'][k] for k in ['raw_amount', 'nonmerch', 'badprice', 'gross', 'returns', 'net', 'cm']})
print('naive', out['naive']); print('ratio', out['ratio'])
print('max abs recon diff', max(abs(r[3]) for t in R for r in t['rows']))
