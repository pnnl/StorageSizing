import pandas as pd
from StorageSizingModule import StorageSizingModule
import argparse
import json
import os


def storage_sizing(zones, estimate, scenario, technology, out_file, data_dir, solver='highs', rep=False):
    """
    Size batteries for each zone
    """
    out = pd.DataFrame()  # dataframe for outputs
    for zone in zones:
        bsm = StorageSizingModule(zone=zone, estimate=estimate, scenario=scenario, technology=technology,
                                  data_dir=data_dir, solver=solver, rep=rep)
        bsm.size_storage()
        out = pd.concat([out, bsm.out])
        out.to_csv(out_file)  # save file iteratively to allow early stopping
    out.loc['Total'] = out.sum()
    out.to_csv(out_file)

def load_config(config_path):
    with open(config_path, 'r') as f:
        return json.load(f)

def main():
    parser = argparse.ArgumentParser(description='Storage Sizing Script')
    parser.add_argument('--estimate', type=str, help='Storage cost maturation estimate (Low, Point, High)')
    parser.add_argument('--scenario', type=str, help='Generation portfolio scenario')
    parser.add_argument('--technology', type=str, help='Storage technology availability (existing, advanced)')
    parser.add_argument('--rep', action='store_true', help='Use representative periods')
    parser.add_argument('--solver', type=str, help='Solver to use (e.g., gurobi, highs)')
    parser.add_argument('--out_file', type=str, help='Output file path')
    parser.add_argument('--data_dir', type=str, help='Input data directory')
    parser.add_argument('--zones', type=str, nargs='+', help='List of zones to size storage for')
    parser.add_argument('--config', type=str, help='Path to JSON config file')

    args = parser.parse_args()

    # Default parameters
    params = {
        'estimate': 'Point',
        'scenario': 'bau',
        'technology': 'existing',
        'rep': False,
        'solver': 'highs',
        'out_file': None,
        'data_dir': 'data/',
        'zones': None
    }

    # Load from config file if provided
    if args.config:
        config_params = load_config(args.config)
        params.update(config_params)

    # Override with CLI arguments if provided
    for key in params:
        arg_val = getattr(args, key, None)
        if arg_val is not None:
            params[key] = arg_val

    # Handle rep flag
    if args.rep:
        params['rep'] = True

    # Zones
    if params['zones'] is None:
        zones = pd.read_csv(os.path.join(params['data_dir'], f'curtailment_{params["scenario"]}.csv'), index_col=0).columns.tolist()
        params['zones'] = zones

    # Output file
    if params['out_file'] is None:
        out_dir = 'results/'
        rep_str = '_rep' if params['rep'] else ''
        params['out_file'] = f"{out_dir}{params['scenario']}_{params['estimate']}_{params['technology']}{rep_str}.csv"

    storage_sizing(
        params['zones'],
        params['estimate'],
        params['scenario'],
        params['technology'],
        params['out_file'],
        params['data_dir'],
        params['solver'],
        params['rep']
    )

if __name__ == '__main__':
    main()