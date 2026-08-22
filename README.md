# Concealed Hot Wall Condenser Simulation, Side by Side Configuration

This project models a side by side refrigerator, freezer on one side, fresh food on the other, that uses a concealed hot wall condenser instead of the machine room MCHX condenser normally used in that configuration. In this design the refrigerant tube is routed behind the outer steel sheet of the cabinet itself, across the back wall and both side walls, so the cabinet skin doubles as the condenser surface, instead of relying on a separate MCHX condenser sitting in the machine room compartment at the bottom of the unit.

The project has three parts, matching how I actually built it.

## 1. Side by side concealed condenser model
Based on the published fin based framework in Espindola et al. (2020). The tube is broken into passes across the back wall and the two side walls, routed in series. Each pass is attached to the inside face of the outer steel sheet using aluminium tape, and the tape itself is treated as part of the extended surface, since it conducts heat sideways into the sheet along with the sheet itself. Heat spreads sideways through the tape and the steel and is rejected to the room by natural convection and radiation. The refrigerant side is treated zone by zone along the tube length, an initial desuperheating zone, then two phase condensation zones, then subcooling toward the end, each with its own heat transfer behaviour, since lumping the whole tube at one temperature understates how much of the tube length is actually doing the condensing work. The same tube also leaks some heat inward through the foam toward the food compartments, which is tracked separately per wall.

## 2. Side by side cabinet heat load model
A thermal resistance network covering the bare walls (steel sheet, foam insulation, inner liner) for the freezer and fresh food compartments separately, the door gaskets for both doors, and the partition wall between the two compartments, since heat crossing the partition adds load to the colder freezer side. This gives the total heat gain the compressor has to remove to hold the cabinet at its setpoints.

## 3. Full VCRS cycle coupling
This ties the condenser and heat load models together with a compressor model and a capillary tube correlation into one steady state solver. It runs a nested iteration, an outer loop that converges the condensing pressure so the condenser rejects exactly as much heat as the compressor is putting into the refrigerant, and an inner loop that converges compressor speed so the cycle's cooling capacity matches the cabinet's actual heat load. The capillary tube is modeled using a Sarker-Jeong style correlation rather than a simple curve fit, and a suction line heat exchanger is coupled in on the subcooling and superheat sides, since that is part of how the real cycle behaves.

## A note on the numbers
The geometry, pass lengths, target heat rejection, and other dimensions used here are generic and illustrative. This project demonstrates the modeling approach and the coupling structure, not any specific product's real specifications.

## Tools
Python, CoolProp, NumPy, Matplotlib

## How to run it
pip install coolprop numpy matplotlib
python vcrs_coupling.py

## Files
hot_wall_condenser.py has the side by side concealed condenser model.
cabinet_heat_load.py has the side by side cabinet heat load network.
vcrs_coupling.py couples both of the above with the compressor and capillary tube model and solves the full cycle to steady state.
