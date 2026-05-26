import numpy as np
import pandas as pd
import pyomo.environ as pyo
from utils.TimeSeriesClustering import Feature, Cluster
from pyomo.contrib.appsi.base import SolverFactory


class StorageSizingModule:
    def __init__(self, zone, estimate='Point', scenario='bau', technology='existing',
                 data_dir='data/', solver='highs', year=2030, rep=False):
        """Class for sizing storage

        :param zone: balancing area
        :param estimate: storage cost maturation estimate
        :param scenario: generation portfolio scenario
        :param technology: consider existing or advanced candidate technologies
        :param data_dir: path to directory with input data
        :param year: year for cost in the ESGC data (2023 or 2030)
        :param rep: use representative periods (True) or 8760 (False)
        """
        self.zone = zone

        self.estimate = estimate
        self.scenario = scenario
        self.technology = technology
        self.rep = rep

        self.year = year

        self.solver = solver

        self.data_dir = data_dir

        self.dollar_scale = 1E6  # scale for cost, assuming native units of $
        self.power_scale = 1E3  # scale for power, assuming native units of MW

        self.cost_ls = 50e3 / self.dollar_scale * self.power_scale # load shedding penalty ($/MW)
        self.M = 10 ** 6 / self.power_scale  # bounds for storage power; only necessary to reduce solution space
        self.Me = 10 ** 8 / self.power_scale  # bounds for storage energy; only necessary to reduce solution space

        # attributes which will be created later
        self.out = None
        self.first = None
        self.last = None
        self.storage_params = None
        self.shed = None
        self.spillage = None
        self.load = None
        self.lmp = None
        self.max_import = None
        self.max_load_shed = None
        self.pcm_params = None
        self.net_imports = None
        self.model = None
        self.w_d = None

        self.shed_mw = None
        self.shed_hours = None
        self.installed_power = None
        self.total_charged = None
        self.total_discharged = None
        self.total_bought = None
        self.curtailment = None
        self.out = None

    def size_storage(self):
        """
        This method calls all the methods of this class in the appropriate sequence.
        """
        self.load_data()
        self.build_model()
        self.solve_model()
        self.analytics()

    def load_data(self):
        """
        Load the data
        """

        # proposing to leave this hard coded
        try:
            db = pd.read_excel('data/ESGC_Cost_Performance_Database_v2024.xlsx', sheet_name='Database')
        except FileNotFoundError:
            print(f'ESGC database not found at {self.data_dir}. Exiting...')
            exit()
        if self.technology == 'existing':
            db = db[db['Technology'].isin(['Lead Acid', 'Lithium-ion LFP', 'Lithium-ion NMC'])]#, 'PSH'])]
        else:
            db = db[~db['Technology'].isin(['PSH', 'CAES'])]
        db = db[db['Power_MW'] == 1000].drop(columns='Power_MW')
        db = db[db['Year'] == self.year].drop(columns='Year')
        db = db[db['Estimate_type'] == self.estimate].drop(columns='Estimate_type')
        db['project'] = db['Technology'] + '_' + db['Duration_hr'].astype(str)
        db = db.set_index('project')
        db = db.drop(columns=['Parameter_category', 'Technology', 'Duration_hr'])
        db = db[db['Parameter'].isin(['RTE (%)', 'Calendar Life (yrs)', 'Duration_hr', 'Total Installed Cost ($)'])]
        db = db.pivot(columns='Parameter')
        db.columns = db.columns.get_level_values('Parameter')
        db['duration'] = db.index.str.split('_').str[1].astype(int)
        db = db.rename(columns={'RTE (%)': 'RTE', 'Calendar Life (yrs)': 'lifetime', 'Duration_hr': 'duration',
                                'Total Installed Cost ($)': 'power_cost'})

        r = 0.05
        db['crf'] = db['lifetime'].pow(r*(1+r))/(db['lifetime']-1).pow(1+r)

        # db['power_cost'] = db['power_cost'] / db['lifetime'] / 1000 / self.dollar_scale * self.power_scale  # convert
        db['power_cost'] = db['power_cost'] * db['crf'] / 1000 / self.dollar_scale * self.power_scale  # convert
        # to cost per MW per year, then apply scales
        db['charge_efficiency'] = db['RTE'] ** 0.5
        db['discharge_efficiency'] = db['RTE'] ** 0.5
        self.storage_params = db

        try:
            spillage = pd.read_csv(f'data/curtailment_{self.scenario}.csv')[self.zone] / self.power_scale
            shed = pd.read_csv(f'data/load_shed_{self.scenario}.csv')[self.zone] / self.power_scale
            load = pd.read_csv(f'data/load_{self.scenario}.csv')[self.zone] / self.power_scale
            lmp = pd.read_csv(f'data/lmps_{self.scenario}.csv')[self.zone] / self.dollar_scale * self.power_scale
            self.shed = shed.copy()
            self.spillage = spillage.copy()
            self.load = load.copy()
            self.lmp = lmp.copy()
        except FileNotFoundError:
            print(f'PCM inputs for {self.scenario} not found at {self.data_dir}.')
            return

        if self.rep:
            n_clusters = 37
            normalization_method = '01'
            fit_method = 'medoid'
            center_rep = 'medoid'

            spillage_feat = Feature(spillage)
            spillage_feat.normalize().reshape()

            shed_feat = Feature(shed)
            shed_feat.normalize().reshape()

            load_feat = Feature(load)
            load_feat.normalize().reshape()

            data = np.concatenate((spillage_feat.data, shed_feat.data, load_feat.data), axis=2)

            # cluster data
            cluster_data = Cluster(data, n_clusters)
            cluster_data.fit(fit_method).get_rep(center_rep)

            self.out = pd.DataFrame([])
            self.out['day'] = cluster_data.center_idx
            self.out['weight'] = cluster_data.weights
        ###

        self.pcm_params = pd.concat([spillage, shed, load, lmp], axis=1)
        self.pcm_params.columns = ['curt', 'shed', 'load', 'lmp']
        if self.rep:
            self.first, self.last = 0, 23
            self.pcm_params['hour'] = list(range(24)) * 365
            self.pcm_params['day'] = (np.arange(8760) / 24).astype(int)

            self.pcm_params = self.pcm_params[self.pcm_params.day.isin(self.out.day)]
            self.pcm_params = self.pcm_params.set_index(['day', 'hour'])
        else:
            self.first, self.last = self.pcm_params.index[0], self.pcm_params.index[-1]
            self.pcm_params['day'] = 0
            self.pcm_params['hour'] = range(8760)
            self.pcm_params = self.pcm_params.set_index(['day', 'hour'])
        self.max_load_shed = self.shed.max()

        self.pcm_params = self.pcm_params.stack().to_dict()

        try:
            self.max_import = pd.read_csv(f'data/import_limits_{self.scenario}.csv', index_col=0).loc[self.zone, 'Limit'] / self.power_scale
            self.net_imports = pd.read_csv(f'data/net_imports_{self.scenario}.csv', index_col=0)[self.zone] / self.power_scale

            # self.max_import = flow_limits[flow_limits.index.str.contains(self.zone)].Limit.sum()

            # self.imports = flows[flows['to'] == self.zone].drop(columns=['line', 'from', 'to']).sum() - flows[
            #     flows['from'] == self.zone].drop(columns=['line', 'from', 'to']).sum()

            if self.rep:
                self.net_imports = self.net_imports.reset_index(drop=True).to_frame()
                self.net_imports['hour'] = list(range(24)) * 365
                self.net_imports['day'] = (np.arange(8760) / 24).astype(int)

                self.net_imports = self.net_imports[self.net_imports.day.isin(self.out.day)]
                self.net_imports = self.net_imports.set_index(['day', 'hour'])
                self.net_imports = self.net_imports.to_dict()[self.zone]
            else:
                self.net_imports = self.net_imports.reset_index(drop=True).to_frame()
                self.net_imports['day'] = 0
                self.net_imports['hour'] = range(8760)
                self.net_imports = self.net_imports.set_index(['day', 'hour'])
                self.net_imports = self.net_imports.to_dict()[self.zone]

        except FileNotFoundError:
            print(f'Transmission inputs not found at {self.data_dir}.')
            print(f'Using default market limits.')


    def build_model(self):
        """
        Build the pyomo model
        """
        ##################
        # Sets
        ##################
        t_set = np.arange(self.first, self.last + 1).tolist()
        s_set = self.storage_params.index.tolist()

        ##################
        # self.model
        ##################
        self.model = pyo.ConcreteModel(name='StorageSizing')

        if self.rep:
            self.model.d = self.out.day.tolist()
            self.w_d = self.out.set_index('day')['weight'].to_dict()
        else:
            self.model.d = [0]
            self.w_d = {0: 1}
        self.model.t = t_set
        self.model.s = s_set

        ##################
        # Variables
        ##################
        self.model.c = pyo.Var(self.model.s, domain=pyo.NonNegativeReals, bounds=(0, self.M))
        self.model.ce = pyo.Var(self.model.s, domain=pyo.NonNegativeReals, bounds=(0, self.Me))
        self.model.e = pyo.Var(self.model.s, self.model.d, self.model.t, domain=pyo.NonNegativeReals, bounds=(0, self.Me))
        self.model.p = pyo.Var(self.model.s, self.model.d, self.model.t, bounds=(-1 * self.M, self.M))
        self.model.p_ch = pyo.Var(self.model.s, self.model.d, self.model.t, domain=pyo.NonNegativeReals, bounds=(0, self.M))
        self.model.p_dch = pyo.Var(self.model.s, self.model.d, self.model.t, domain=pyo.NonNegativeReals, bounds=(0, self.M))

        self.model.curtailment = pyo.Var(self.model.d, self.model.t, domain=pyo.NonNegativeReals, bounds=(0, self.M))
        self.model.load_shedding = pyo.Var(self.model.d, self.model.t, domain=pyo.NonNegativeReals, bounds=(0, self.M))

        self.model.purchased_energy = pyo.Var(self.model.d, self.model.t, domain=pyo.NonNegativeReals, bounds=(0, self.M))

        ##################
        # Constraints
        ##################
        # power balance
        def power_balance_rule(model, d, t):
            return sum(model.p[s, d, t] for s in model.s) + self.pcm_params[d, t, 'curt'] \
                - model.curtailment[d, t] + model.purchased_energy[d, t] == self.pcm_params[d, t, 'shed'] - \
                model.load_shedding[d, t]

        self.model.power_balance = pyo.Constraint(self.model.d, self.model.t, rule=power_balance_rule)

        # storage-investment
        def storage_dch_capacity_rule(model, s, d, t):
            return model.p_ch[s, d, t] <= model.c[s]

        self.model.storage_dch_capacity = pyo.Constraint(self.model.s, self.model.d, self.model.t,
                                                         rule=storage_dch_capacity_rule)

        def storage_ch_capacity_rule(model, s, d, t):
            return model.p_dch[s, d, t] <= model.c[s]

        self.model.storage_ch_capacity = pyo.Constraint(self.model.s, self.model.d, self.model.t,
                                                        rule=storage_ch_capacity_rule)

        # storage duration
        def storage_duration_rule(model, s):
            return model.c[s] * self.storage_params.loc[s, 'duration'] == model.ce[s]

        self.model.storage_duration = pyo.Constraint(self.model.s, rule=storage_duration_rule)

        # storage power injection
        def storage_power_injection_rule(model, s, d, t):
            return model.p[s, d, t] == model.p_dch[s, d, t] - model.p_ch[s, d, t]

        self.model.storage_power_injection = pyo.Constraint(self.model.s, self.model.d, self.model.t,
                                                            rule=storage_power_injection_rule)

        # storage state of charge
        def storage_soc_tracking_rule(model, s, d, t):
            if t == t_set[0]:
                t_prev = t_set[-1]
            else:
                t_prev = t - 1
            return model.e[s, d, t] == model.e[s, d, t_prev] + model.p_ch[s, d, t] * self.storage_params.loc[
                s, 'charge_efficiency'] \
                - model.p_dch[s, d, t] / self.storage_params.loc[s, 'discharge_efficiency']

        self.model.storage_soc_tracking = pyo.Constraint(self.model.s, self.model.d, self.model.t,
                                                         rule=storage_soc_tracking_rule)

        # storage soc max
        def storage_soc_max_rule(model, s, d, t):
            return model.e[s, d, t] <= model.ce[s]

        self.model.storage_soc_max = pyo.Constraint(self.model.s, self.model.d, self.model.t, rule=storage_soc_max_rule)

        def max_purchased_energy_rule(model, d, t):
            if self.pcm_params[d, t, 'shed'] > 0:
                return model.purchased_energy[d, t] == 0
            else:
                if self.max_import is not None:
                    return model.purchased_energy[d, t] <= max(0, self.max_import - self.net_imports[d, t])
                else:
                    return model.purchased_energy[d, t] <= max(0, self.load.max())
        self.model.max_purchased_energy = pyo.Constraint(self.model.d, self.model.t, rule=max_purchased_energy_rule)

        def max_curtailment_rule(model, d, t):
            return model.curtailment[d, t] <= self.pcm_params[d, t, 'curt']

        self.model.max_curtailment = pyo.Constraint(self.model.d, self.model.t, rule=max_curtailment_rule)
        ##################
        # Objective
        ##################
        def inv_cost_rule(model):
            return sum(model.c[s] * self.storage_params.loc[s, 'power_cost'] for s in model.s)
        self.model.inv_cost = pyo.Expression(rule=inv_cost_rule)
        def pow_cost_rule(model):
            return sum(self.w_d[d] * (model.purchased_energy[d, t]) * max(0, self.pcm_params[d, t, 'lmp']) for t in
                      self.model.t for d in model.d)
        self.model.pow_cost = pyo.Expression(rule=pow_cost_rule)

        def objective_rule(model):
            return sum(model.c[s] * self.storage_params.loc[s, 'power_cost'] for s in model.s) \
                + sum(self.w_d[d] * self.cost_ls * model.load_shedding[d, t] for t in model.t for d in model.d) \
                + sum(self.w_d[d] * (model.purchased_energy[d, t]) * max(0, self.pcm_params[d, t, 'lmp']) for t in
                      self.model.t for d in model.d)\
                + sum(model.p_ch[s, d, t] * 1 / self.dollar_scale * self.power_scale for s in model.s for t in model.t for d in model.d)

        self.model.obj = pyo.Objective(rule=objective_rule, sense=pyo.minimize)

    def solve_model(self):
        """
        Solve the model
        """
        self.model.dual = pyo.Suffix(direction=pyo.Suffix.IMPORT_EXPORT)
        if self.solver == 'maingo':
            solver = SolverFactory(self.solver)
            solver.maingo_options["loggingDestination"] = 3
            results = solver.solve(self.model)
        else:
            solver = pyo.SolverFactory(self.solver)
            results = solver.solve(self.model, tee=True)

        if results.solver.termination_condition == pyo.TerminationCondition.infeasible:
            print('infeasible zone: ', self.zone)

    def analytics(self):
        """
        Create the analytics for the solution.
        """

        def parse_sol(var):
            var = pd.Series(var.extract_values(), index=var.extract_values().keys())
            if isinstance(var.index, pd.MultiIndex):
                var = var.unstack().T
            else:
                var = var
            return var

        out = pd.concat([parse_sol(self.model.c), parse_sol(self.model.ce)], axis=1)
        out.columns = ['Power', 'Energy']

        self.shed_mw = parse_sol(self.model.load_shedding).sum().sum()*self.power_scale
        self.shed_hours = parse_sol(self.model.load_shedding).astype(bool).sum().sum()
        self.installed_power = parse_sol(self.model.c)*self.power_scale
        self.total_charged = parse_sol(self.model.p_ch).sum().sum()*self.power_scale
        self.total_discharged = parse_sol(self.model.p_dch).sum().sum()*self.power_scale
        self.total_bought = parse_sol(self.model.purchased_energy).sum().sum()*self.power_scale
        self.curtailment = parse_sol(self.model.curtailment).sum().sum()*self.power_scale

        print(f'Installed {round(self.installed_power.sum())} MW in zone {self.zone}')

        self.out = self.installed_power.tolist()
        self.out.append(self.total_charged)
        self.out.append(self.total_discharged)
        self.out.append(self.total_bought)
        self.out.append(self.shed_mw)
        self.out.append(self.shed_hours)
        self.out.append(self.curtailment)
        self.out.append(self.shed.sum()*self.power_scale)
        self.out.append(self.shed.astype(bool).sum())
        self.out.append(self.spillage.sum()*self.power_scale)
        self.out = pd.DataFrame(self.out, columns=[self.zone], index=self.model.s + ['Total Charge Energy (MWh)',
                                                                                     'Total Discharge Energy (MWh)',
                                                                                     'Total Bought Energy (MWh)',
                                                                                     'Shed (MWh)', 'Shed Hours',
                                                                                     'Curtailment (MWh)',
                                                                                     'Original Shed (MWh)',
                                                                                     'Original Shed Hours',
                                                                                     'Original Curtailment (MWh)']).T
        # import matplotlib.pyplot as plt
        # e = parse_sol(self.model.e).sum(axis=1)
        # fig, ax = plt.subplots()
        # e.plot(ax=ax)
        # plt.show()