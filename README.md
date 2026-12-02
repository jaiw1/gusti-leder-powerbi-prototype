# Star-schema sales report prototype (public data)

A browser simulation of a Power BI report built on the public **UCI Online Retail II** dataset (about 1.07M order lines, UK online retailer, 2009–2011, CC BY 4.0):

- star schema: FactSales at order-line grain with Date, Product, Country, Channel and Customer dimensions
- DAX measures for gross sales, returns, net sales, COGS, fulfilment cost and contribution margin
- report page with filters by date, country, SKU and channel, and a live reconciliation bar
- reconciliation page showing raw-to-model totals match at every level (total, year, month, country, channel, SKU), the exclusion bridge, and the duplicate-product-key trap (+33% inflation) the checks caught

Live page: https://jaiw1.github.io/gusti-leder-powerbi-prototype/

`build_star_schema.py` rebuilds `data.json` from the source file (download it from https://archive.ics.uci.edu/dataset/502/online+retail+ii). `template.html` plus `data.json` produce `index.html`.

Unit cost (60% of each SKU's median price) and fulfilment cost (£0.30 per sales line) are stated assumptions; the dataset has no cost data. Channel is a proxy (customer ID present vs guest). Not Gusti Leder data.
