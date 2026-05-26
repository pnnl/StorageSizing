import pandas as pd

scenario = 'Y2005'
h5_file = f'../h5_inputs/{scenario}.h5'

exclude_zones = ['AESO', 'BCHA', 'CFE', 'CHPD', 'TH_Malin', 'TH_Mead', 'TH_PV']

load_shed = pd.read_hdf(h5_file, key="/area/unserved_load")

load = pd.read_hdf(h5_file, key="/area/load")

lmp_loss = pd.read_hdf(h5_file, key="/area/lmp_loss")
lmp_congestion = pd.read_hdf(h5_file, key="/area/lmp_congestion")
lmp_gen = pd.read_hdf(h5_file, key="/area/load_avg_lmp")
lmp = lmp_loss + lmp_gen + lmp_congestion

curtailment = pd.read_hdf(h5_file, key="/area/total_spillage")

branch = pd.read_hdf(h5_file, key="/mdb/branch")
bus = pd.read_hdf(h5_file, key="/mdb/bus").set_index('BusID')
loadarea = pd.read_hdf(h5_file, key="/mdb/loadarea").set_index('LoadAreaID')
# flows = pd.read_hdf(h5_file, key="/branch/flow")
imports = pd.read_hdf(h5_file, key="/area/total_import_flow")
exports = pd.read_hdf(h5_file, key="/area/total_export_flow")

bus['LoadAreaName'] = loadarea.loc[bus['LoadAreaID'], 'LoadAreaName'].astype(str).values

branch['BranchName'] = branch['FromBus'].astype(str) + '_' + branch['ToBus'].astype(str)
branch = branch[branch['FromBus'].isin(bus.index)]
branch = branch[branch['ToBus'].isin(bus.index)]

branch['FromArea'] = bus.loc[branch['FromBus'], 'LoadAreaName'].values
branch['ToArea'] = bus.loc[branch['ToBus'], 'LoadAreaName'].values

branch['BranchNameArea'] = [f'{f}_{t}' for f, t in zip(branch['FromArea'], branch['ToArea'])]
branch['BranchNameAreaSorted'] = [f'{f}_{t}' if f < t else f'{t}_{f}' for f, t in zip(branch['FromArea'], branch['ToArea'])]
branch = branch.drop_duplicates(subset='BranchName')
branch = branch.set_index("BranchName")

flow_limit = branch.set_index('BranchNameArea')['SummerA'].groupby(level=0).sum()
flow_limit = flow_limit.loc[[c.split('_')[0]!=c.split('_')[1] for c in flow_limit.index]]

import_limit = pd.Series([flow_limit[flow_limit.index.str.contains(a)].sum() for a in loadarea['LoadAreaName'].astype(str)], index=loadarea['LoadAreaName'].astype(str), name='Limit')
import_limit.index.name = 'Interface'

net_import = imports - exports

load_shed = load_shed.loc[:, ~load_shed.columns.isin(exclude_zones)]
curtailment = curtailment.loc[:, ~curtailment.columns.isin(exclude_zones)]
lmp = lmp.loc[:, ~lmp.columns.isin(exclude_zones)]
load = load.loc[:, ~load.columns.isin(exclude_zones)]
net_import = net_import.loc[:, ~net_import.columns.isin(exclude_zones)]
import_limit = import_limit[~import_limit.index.isin(exclude_zones)]

load_shed.to_csv(f'../data/load_shed_{scenario}.csv')
curtailment.to_csv(f'../data/curtailment_{scenario}.csv')
lmp.to_csv(f'../data/lmps_{scenario}.csv')
load.to_csv(f'../data/load_{scenario}.csv')
import_limit.to_csv(f'../data/import_limits_{scenario}.csv')
net_import.to_csv(f'../data/net_imports_{scenario}.csv')