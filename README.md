# Bottle Fill Checks

A single-page tool for recording filled-bottle weights, converting them to fill volume, and producing fill reports.

## How to use
Open `index.html` in a browser (Chrome or Edge). It needs no server or install. You can copy the file to a plant PC and open it there.

1. **Products & settings**: enter each product's labeled volume (fl oz), density (g/mL), the tare weight of an empty bottle plus cap, and lower and upper fill limits. Choose the scale's weight unit and your line names.
2. **Record weights**: pick the product, line, shift and operator, then key in the gross weight for each filler head. Press Enter to move to the next head. Volume and pass/fail show live.
3. **Records**: filter, export to CSV for Excel, or delete mistakes.
4. **Reports**: choose a date range and product to see the average fill, giveaway, standard deviation, under/over counts, a per-bottle chart, and a per-head breakdown. Print or save it as a PDF, or export a summary CSV.

## The calculation
```
net weight (g)  = gross weight - tare
volume (mL)     = net weight / density
volume (fl oz)  = mL / 29.5735
```

## Important
- The product values that come with the app are **examples**. Replace them with your own measured tare weights and QA-approved densities and limits.
- Data is stored in the browser's local storage on that one computer. Use **Download backup** regularly.
