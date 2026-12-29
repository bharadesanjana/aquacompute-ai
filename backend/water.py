from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

NonnegativeFactor = Annotated[float, Field(strict=True, ge=0, le=1_000_000, allow_inf_nan=False)]


class WaterAssumptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cooling_l_per_kwh: NonnegativeFactor
    electricity_l_per_kwh: NonnegativeFactor


def estimate_water(energy_kwh, factors):
    direct = energy_kwh * factors.cooling_l_per_kwh
    indirect = energy_kwh * factors.electricity_l_per_kwh
    return {"direct_water_l": direct, "indirect_water_l": indirect, "total_water_l": direct + indirect}
