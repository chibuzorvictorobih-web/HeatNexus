# HeatNexus

**Industrial heat integration, waste heat recovery and techno-economic optimisation**

HeatNexus compares utility-only operation, direct process heat recovery, and direct recovery with an industrial heat pump. The Streamlit dashboard turns hot and cold process stream data into pinch targets, an interval-based exchanger allocation, and an investment comparison.

## Deploy on Streamlit Community Cloud

1. Extract `HeatNexus.zip`. Create a GitHub repository named **HeatNexus** and upload the **contents** of the extracted `HeatNexus` folder. Keep `app.py`, `heatnexus.py`, `requirements.txt`, and `data/` at the repository root. Include `.streamlit/config.toml` for the dashboard theme.
2. Sign in at [Streamlit Community Cloud](https://share.streamlit.io/) and select **Create app**. Choose the repository, the branch containing your files (typically `main`), and **`app.py`** as the main file path.
3. Select **Python 3.12** in Advanced settings, then deploy. No API keys or secrets are required. Open the app and click **Calculate**.

[Official Streamlit deployment guide](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy)

**Suggested GitHub description**

> Streamlit dashboard for industrial pinch analysis, heat exchanger allocation, heat pump screening, and techno-economic comparison.

## Run locally

Use Python 3.12. Run these commands from the project folder in a virtual environment.

```sh
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

## Run a study

1. Start with the **Fictional process plant** or **Published four-stream benchmark**. To use custom data, download the example CSV and upload it after editing. You can also edit the stream grid directly.
2. Set the process approach temperature, heat transfer coefficient and heat pump limits. Enter utility prices, emissions factors and capital assumptions in a single currency. Set the pump capacity to zero to turn it off.
3. Click **Calculate**. Review the targets and exchanger matches, then compare investment and emissions. Use **Methods & export** to download the inputs, assumptions and result tables for the last calculation.

| CSV column | Meaning |
| --- | --- |
| `stream` | Unique stream name |
| `type` | `hot` for a stream that needs cooling, `cold` for a stream that needs heating |
| `supply_c` | Inlet temperature in °C |
| `target_c` | Desired outlet temperature in °C |
| `cp_kw_per_k` | Heat capacity flow rate (mass flow × specific heat), kW/K |

The tool accepts 2–24 streams with at least one hot and one cold stream. Use a consistent steady operating point. The sample plant, tariffs, emissions factors and equipment costs are illustrative and do not represent measurements or quotations.

## Calculation methods

### Heat cascade and exchanger allocation

For each stream, duty is `CP × |T_supply − T_target|`. Hot temperatures are shifted down by half the minimum approach and cold temperatures up by half. Within each shifted interval, the net heat contribution is `(ΣCP_hot − ΣCP_cold) × interval width`. The initial utility input raises the lowest cumulative residual to zero if it would otherwise be negative. The final corrected residual is the cooling target. The grand composite curve plots corrected residuals at shifted temperatures. The composite curves use actual temperatures with the cold curve offset by the minimum cooling duty.

The interval allocation walks down the shifted temperature scale. Unused hot segments can serve equal or lower shifted-temperature cold segments. Unmet cold duty becomes external heating, and unmatched hot duty becomes external cooling. This maximises direct heat recovery for the specified minimum approach in the constant-CP model. A match is represented by parallel branch fractions of the interval segments. Countercurrent terminal differences give LMTD. Area is summed as `Q / (U × LMTD)` using one user-entered U. Thermal entropy generation for a match is `Q × (mean(1/T_cold) − mean(1/T_hot))`, where the mean over a segment is `ln(T_high/T_low)/(T_high − T_low)` using kelvin. Thermal exergy destruction is `T_ambient × entropy generation`.

The approach sweep tests discrete values (5, 10, 15, 20, 25, 30 and 40 K, plus the entered value) with the same assumptions. The optimal utility targets are exact for the model. The match sequence is heuristic and the sweep identifies the highest NPV among its sampled configurations. Total area and active stream-pair count are cost proxies. One pair may represent several exchangers or branch splits in a detailed design.

### Heat pump

Residual hot intervals can supply the evaporator when their lowest temperature meets the evaporator approach. Residual cold intervals can accept condenser heat when their highest temperature meets the condenser approach. Intervals are split at these temperature limits. The heating COP is `Carnot fraction × T_cond,K / (T_cond,K − T_evap,K)`. Heating is limited by nameplate capacity, eligible sink demand, and eligible source duty divided by `1 − 1/COP`. Compressor power is `Q_heat/COP` and extracted waste heat is `Q_heat − power`. This is a second-stage screen after direct allocation, with fixed saturation temperatures and an illustrative part-load assumption of constant COP.

### Economics, emissions and uncertainty

- Annual boiler fuel is delivered heating × annual hours ÷ boiler efficiency. Electricity is compressor power × hours. Cooling energy is the rejected heat duty × hours. Dividing each by 1,000 converts kWh to MWh.
- Annual operating cost includes utility costs and fixed maintenance as a percentage of installed CAPEX. Exchanger investment includes a fixed cost, an area cost and a stream-pair cost. A heat pump with eligible output is costed at nameplate capacity.
- NPV discounts constant year-end annual operating savings against the utility-only baseline and deducts initial CAPEX. Simple payback divides CAPEX by positive annual savings. Taxes, escalation, salvage and financing are outside the model.
- Operational emissions apply the entered factors to purchased fuel, heat pump electricity and rejected heat. Cooling costs and emissions should include cooling-system energy if relevant.
- The app samples independent uniform changes in fuel, electricity and cooling prices, installed CAPEX and operating hours. Each draw is shared across options to support like-for-like comparison. Annual hours are capped at 8,760. NPV percentiles and the share of positive draws reflect these assumed ranges. No empirical probability model is implied.

This is a steady-state screening tool. Detailed retrofit design requires testing operating schedules, utility temperatures, exchanger arrangements, phase changes, fouling, pressure drop, controllability and vendor performance.

## Verification

```sh
python -m unittest discover -s tests -v
```

At a 20 K approach, the published four-stream case yields **2,900 kW** minimum heating, **600 kW** minimum cooling, **7,700 kW** direct recovery and a **90 °C** shifted pinch (100 °C hot, 80 °C cold). The fictional plant at default settings yields **2,030 kW** direct recovery and an estimated **2.87** heat pump COP. Utility and recovery balances are also checked independently in the tests.

The published data and pinch targets come from the [Northwestern University process design pinch analysis example](https://processdesign.mccormick.northwestern.edu/index.php/Pinch_analysis), which attributes the stream set to Towler and Sinnott.
