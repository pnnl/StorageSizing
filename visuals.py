import pandas as pd
import numpy as np
from matplotlib import pyplot as plt
import matplotlib.cm as cm
import geopandas as gpd
import matplotlib as mpl
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import contextily as cx
import math

class ComparisonVisuals:
    def __init__(self, scenarios, scenario_file_names, image_type):
        """
        This script generates visuals for comparison between scenario.
        Only tested with 2-4 scenarios

        :param scenarios: List of the scenario names to generate files for
        :param scenario_file_names: List of the file names to generate files for
        """

        self.results = {}
        for s, s_file in zip(scenarios, scenario_file_names):
            self.results[s] = pd.read_csv(f'results/{s_file}.csv', index_col=0)

        self.scenarios = scenarios

        self.image_type = image_type

        max_capacity = 0
        for s in self.scenarios:
            tmp = self.results[s].loc[:, self.results[s].columns.str.contains('_')]
            tmp = tmp.drop('Total')
            tmp = tmp.sum(axis=1) / 1000  # visualization scale
            max_capacity = max(max_capacity, tmp.max())
        self.vis_scale = int(500 / max_capacity)
        self.max_capacity = max_capacity


    def map_composite(self):
        if self.max_capacity < 10:
            cap_step = 1
        elif self.max_capacity < 30:
            cap_step = 5
        else:
            cap_step = 10
        def process(BAs, results, name):
            tmp = results.loc[:, results.columns.str.contains('_')]
            tmp = tmp.sum(axis=1) / 1000# * self.vis_scale  # visualization scale
            tmp.name = f'{name}_Capacity'
            tmp = tmp.drop('Total')
            BAs = pd.concat([BAs, tmp], axis=1)

            tmp = results.loc[:, results.columns.str.contains('_')]
            tmp.loc['duration'] = tmp.columns.to_series().str.split('_', expand=True)[1]
            tmp = tmp.T.groupby('duration').sum()
            tmp = tmp / 1000
            tmp = tmp.drop(columns=['Total'])
            tmp.index = tmp.index.astype('int')
            tmp_capacity = tmp.sum(axis=0)
            tmp_capacity[tmp_capacity == 0] = np.nan
            tmp = pd.DataFrame(tmp.values * tmp.index.values.reshape(-1, 1), index=tmp.index, columns=tmp.columns)
            tmp = tmp.sum(axis=0) / tmp_capacity
            tmp.name = f'{name}_Duration'
            tmp = tmp.fillna(0)
            # tmp[tmp>50] = np.nan
            BAs = pd.concat([BAs, tmp], axis=1)

            return BAs


        BAs = pd.read_csv('GIS_inputs/BA_locations.csv')
        BAs = gpd.GeoDataFrame(BAs, geometry=gpd.points_from_xy(BAs.Longitude, BAs.Latitude), crs="EPSG:4326")
        BAs = BAs[~BAs['Load Zone'].str.contains("AESO|BCHA|CFE")]
        BAs = BAs.set_index('Load Zone')
        regions = gpd.read_file('GIS_inputs/BA_boundaries.zip').set_index('Label')
        regions = regions[~regions.index.str.contains('AESO|BCHA|CFE')]

        for s in self.scenarios:
            BAs = process(BAs, self.results[s], s)

        for c in BAs.columns:
            if 'Capacity' in c:
                BAs[c] = np.ceil(BAs[c] / cap_step) * cap_step

        # max_duration = BAs.loc[:, BAs.columns.str.contains('Duration')].max().max()
        # max_capacity = BAs.loc[:, BAs.columns.str.contains('Capacity')].max().max()

        cmap = plt.cm.OrRd  # define the colormap
        # extract all colors from the .jet map
        cmaplist = [cmap(i) for i in range(cmap.N)]

        # create the new map
        cmap = mpl.colors.LinearSegmentedColormap.from_list(
            'Custom cmap', cmaplist, cmap.N)

        # define the bins and normalize
        bounds = [0, 8, 24, 100]
        norm = mpl.colors.BoundaryNorm(bounds, cmap.N)

        fig_row, fig_col = (1, len(self.scenarios)) if len(self.scenarios) < 4 else (2, int(len(self.scenarios)/2))

        if fig_row > 1:
            fig, ax = plt.subplots(fig_row, fig_col, figsize=(6.4*fig_col, 4.8*fig_row))
        else:
            fig, ax = plt.subplots(fig_row, fig_col, figsize=(6.4*fig_col*.85, 4.8*fig_row*.9))
        ax = np.ravel(ax)
        for i, s in enumerate(self.scenarios):
            regions.boundary.plot(ax=ax[i], color='black', alpha=0.5)
            im = BAs.plot(ax=ax[i], column=f'{s}_Duration', markersize=BAs[f'{s}_Capacity']*self.vis_scale, edgecolor='black', cmap=cmap, norm=norm, vmin=0, vmax=self.max_capacity)
            cx.add_basemap(ax[i], crs=regions.crs, attribution=False)

            ax[i].axis('off')
            ax[i].set_title(s)

        legend_elements = [
            Line2D([0], [0], marker='o', color='w', label=f"{int(i - cap_step)}-{int(i)}", markerfacecolor='black',
                   markersize=(i*self.vis_scale) ** 0.5) for i in range(cap_step, int(self.max_capacity) + cap_step, cap_step)]

        if len(self.scenarios)<4:
            ax[len(self.scenarios)-1].legend(handles=legend_elements, ncol=1, title='Capacity (GW)', labelspacing=1.2, bbox_to_anchor=(1.65, 1.05))
            cbax = fig.add_axes([0.80, 0.085, 0.03, 0.75])
        else:
            ax[len(self.scenarios)-3].legend(handles=legend_elements, ncol=1, title='Capacity (GW)', labelspacing=1.2, bbox_to_anchor=(1.3, 0.9))
            cbax = fig.add_axes([0.90, 0.03, 0.03, 0.4])
        cb = mpl.colorbar.ColorbarBase(cbax, cmap=cmap, norm=norm, label='Duration (h)',
                                       spacing='uniform', ticks=bounds, boundaries=bounds, format='%1i')

        plt.tight_layout()
        plt.savefig(f'visuals/map_scenarios_{"-".join(self.scenarios)}.{self.image_type}', bbox_inches='tight')

        plt.show()

    def scatter_technologies(self):
        #what we want to get is a shape for each technology, a color for the scenario
        # and plot the duration discrete on the x axis and the cap on the y
        def process(results):
            tmp = results.loc[:, results.columns.str.contains('_')]
            tmp = tmp.loc['Total'] / 1000

            tmp.index = tmp.index.str.split('_', expand=True)
            tmp = tmp.reset_index().rename(columns={'level_0': 'Technology', 'level_1': 'Duration'}).set_index('Technology')

            return tmp

        fig, ax = plt.subplots()

        symbols = {s: symbol for s, symbol in zip(self.scenarios, ['x', 'o', '+', 'v'])}

        technologies = []
        for s in self.scenarios:
            tmp = process(self.results[s])
            tmp = tmp[tmp['Total']>0].index.unique()
            technologies.extend(tmp)

        technologies = list(set(technologies))
        # technologies = ['Gravitational', 'Hydrogen', 'Lead Acid', 'Lithium-ion LFP']
        colors = cm.tab20(np.linspace(0, 1, len(technologies)))
        colors = {t: c for t, c in zip(technologies, colors)}

        for s in self.scenarios:
            tmp = process(self.results[s])
            tmp = tmp[tmp['Total']>0]
            tmp['Duration'] = tmp['Duration'].astype(int)
            tmp = tmp.sort_values(by='Duration')
            tmp['Duration'] = tmp['Duration'].astype(str)
            ax.scatter(tmp['Duration'], tmp['Total'], marker=symbols[s], color=[colors[t] for t in tmp.index])#

        legend_elements = [Line2D([0], [0], color='black', marker=symbols[s], markersize=10, linestyle='', label=s)
                           for s in self.scenarios
                           ] + [Patch(color=colors[t], label=t) for t in technologies]
        ax.legend(handles=legend_elements)
        plt.xlabel('Duration (hours)')
        plt.ylabel('Capacity (GW)')


        plt.savefig(f'visuals/scatter_techs.{self.image_type}', bbox_inches='tight')

        plt.show()

    def aggregate_numbers(self):
        def process(results, name):
            tmp = results.loc[:, results.columns.str.contains('_')]
            tmp = tmp.sum(axis=1) / 1000
            tmp.name = name
            tmp = tmp.drop('Total')
            tmp = tmp.sum()
            return tmp

        def process_duration(results, name):
            tmp = results.loc[:, results.columns.str.contains('_')]
            tmp.loc['duration'] = tmp.columns.to_series().str.split('_', expand=True)[1]
            tmp = tmp.T.groupby('duration').sum()
            total_cap = tmp['Total'].sum()
            tmp = tmp.reset_index()#[['duration', 'Total']]
            total_energy_cap = (tmp['duration'].astype(int)*tmp['Total'].astype(float)).sum()
            return total_energy_cap/total_cap

        for s in self.scenarios:
            tmp_cap = process(self.results[s], s)
            tmp_duration = process_duration(self.results[s], s)
            print(f'Scenario {s} has {tmp_cap} GW at {tmp_duration} hours duration.')

class Visuals:
    def __init__(self, scenario, scenario_file_name, image_type):
        self.results = pd.read_csv(f'results/{scenario_file_name}.csv', index_col=0)

        self.scenario = scenario
        self.scenario_file_name = scenario_file_name
        self.imagetype = image_type

    def map_input(self, metric):
        BAs = pd.read_csv('GIS_inputs/BA_locations.csv')
        BAs = gpd.GeoDataFrame(BAs, geometry=gpd.points_from_xy(BAs.Longitude, BAs.Latitude), crs="EPSG:4326")
        BAs = BAs[~BAs['Load Zone'].str.contains("AESO|BCHA|CFE")]
        BAs = BAs.set_index('Load Zone')
        regions = gpd.read_file('GIS_inputs/BA_boundaries.zip').set_index('Label')
        regions = regions[~regions.index.str.contains('AESO|BCHA|CFE')]

        input = pd.read_csv(f'data/{metric}_bau.csv', index_col=0)
        input = input.loc[:, input.columns.isin(self.results.index)]

        BAs['event_duration'] = 0
        BAs['event_mw'] = 0

        for c in input.columns:
            prev = 0
            current_event_mw, current_event_duration = 0, 0
            event_duration = []
            event_mw = []
            event_mwh = []
            for s in input[c]:
                if prev == 0 and s > 0:
                    #start event
                    current_event_mw = s
                    current_event_mwh = s
                    current_event_duration = 1
                elif prev > 0 and s > 0:
                    #continuing event
                    current_event_mw = max(s, current_event_mw)
                    current_event_mwh += s
                    current_event_duration += 1
                elif prev > 0 and s == 0:
                    #end of event
                    event_duration.append(current_event_duration)
                    event_mw.append(current_event_mw)
                    event_mwh.append(current_event_mwh)
                prev = s

            if len(event_mw) == 0:
                BAs.loc[c, 'event_duration'] = np.nan
                BAs.loc[c, 'event_mw'] = np.nan
                BAs.loc[c, 'event_mwh'] = np.nan
                continue

            event_duration = [event_duration[i] for i in np.argsort(event_mw)]
            event_mw.sort()

            threshold = 0.80 if metric == 'curtailment' else 0.99
            event_mw = event_mw[int(threshold * len(event_mw)):]
            event_duration = event_duration[int(threshold * len(event_duration)):]
            avg_duration = sum(event_duration)/len(event_duration)
            BAs.loc[c, 'event_duration'] = avg_duration# if metric=='curtailment' else max_duration
            BAs.loc[c, 'event_mw'] = max(event_mw)/1000
            BAs.loc[c, 'event_mwh'] = max(event_mwh)/1000

        BAs['event_duration'] = BAs['event_duration'].clip(upper=40)

        cmap = plt.cm.Reds  # define the colormap
        cmaplist = [cmap(i) for i in range(cmap.N)]

        # create the new map
        cmap = mpl.colors.LinearSegmentedColormap.from_list(
            'Custom cmap', cmaplist, cmap.N)

        vis_scale = int(500 / BAs['event_mw'].max())

        if BAs['event_mw'].max() < 10:
            cap_step = 1
        elif BAs['event_mw'].max() < 30:
            cap_step = 5
        else:
            cap_step = 10

        # bounds = np.arange(0, 80, 5)
        if BAs['event_duration'].max() < 24:
            bounds = np.arange(0, math.ceil(BAs['Duration'].max()/4)*4+1, 4)
        else:
            bounds = np.arange(0, 40+1, 8)
        norm = mpl.colors.BoundaryNorm(bounds, cmap.N)

        fig, ax = plt.subplots(figsize=(6.4, 4.8*.75))
        regions.boundary.plot(ax=ax, color='black', alpha=0.5)
        plot = BAs.plot(ax=ax, column='event_mwh', markersize=BAs['event_mw']*vis_scale, cmap=cmap, norm=norm, legend=True, edgecolor='black',
                 legend_kwds={"label": 'Energy (GWh)', "fmt": "{:.0f}"})

        cx.add_basemap(ax, crs=regions.crs, attribution=False)
        ax.axis('off')

        legend_elements = [
            Line2D([0], [0], marker='o', color='w', label=f"{int(i - cap_step)}-{int(i)}", markerfacecolor='black',
                   markersize=(i*vis_scale) ** 0.5) for i in range(cap_step, int(BAs['event_mw'].max()) + cap_step, cap_step)]


        ax.legend(handles=legend_elements, ncol=1, title='Magnitude (GW)', labelspacing=1.2, bbox_to_anchor=(1.6, 1))

        plt.tight_layout()

        plt.savefig(f'visuals/map_{metric}_{self.scenario}.{self.imagetype}', bbox_inches='tight')
        plt.show()

    def map_composite(self):
        tmp = self.results.loc[:, self.results.columns.str.contains('_')]
        max_capacity = (tmp.drop('Total').sum(axis=1) / 1000).max()
        vis_scale = int(500 / max_capacity)

        if max_capacity < 10:
            cap_step = 1
        elif max_capacity < 30:
            cap_step = 5
        else:
            cap_step = 10

        BAs = pd.read_csv('GIS_inputs/BA_locations.csv')
        BAs = gpd.GeoDataFrame(BAs, geometry=gpd.points_from_xy(BAs.Longitude, BAs.Latitude), crs="EPSG:4326")
        BAs = BAs[~BAs['Load Zone'].str.contains("AESO|BCHA|CFE")]
        BAs = BAs.set_index('Load Zone')
        regions = gpd.read_file('GIS_inputs/BA_boundaries.zip').set_index('Label')
        regions = regions[~regions.index.str.contains('AESO|BCHA|CFE')]

        tmp = self.results.loc[:, self.results.columns.str.contains('_')].copy()
        tmp = tmp.sum(axis=1) / 1000 #visualization scale
        tmp.name = 'Capacity'
        tmp = tmp.drop('Total')
        BAs = pd.concat([BAs, tmp], axis=1)

        tmp = self.results.loc[:, self.results.columns.str.contains('_')].copy()
        tmp.loc['duration'] = tmp.columns.to_series().str.split('_', expand=True)[1]
        tmp = tmp.T.groupby('duration').sum()
        tmp = tmp / 1000
        tmp = tmp.drop(columns=['Total'])
        tmp.index = tmp.index.astype('int')
        tmp_capacity = tmp.sum(axis=0)
        tmp_capacity[tmp_capacity == 0] = np.nan
        tmp = pd.DataFrame(tmp.values * tmp.index.values.reshape(-1, 1), index=tmp.index, columns=tmp.columns)
        tmp = tmp.sum(axis=0)# / tmp_capacity
        tmp.name = 'Duration'
        tmp = tmp.fillna(0)

        BAs = pd.concat([BAs, tmp], axis=1)

        cmap = plt.cm.Reds  # define the colormap
        cmaplist = [cmap(i) for i in range(cmap.N)] #extract colors

        # create the new map
        cmap = mpl.colors.LinearSegmentedColormap.from_list(
            'Custom cmap', cmaplist, cmap.N)

        # define the bins and normalize
        if BAs['Duration'].max() < 24:
            bounds = np.arange(0, math.ceil(BAs['Duration'].max()/4)*4+1, 4)
        else:
            bounds = np.arange(0, 40+1, 8)


        # bounds = np.arange(0, 80, 5)#int(BAs.Duration.max()), 5)
        # bounds = np.arange(0, 20, 4)#int(BAs.Duration.max()), 5)
        norm = mpl.colors.BoundaryNorm(bounds, cmap.N)

        fig, ax = plt.subplots(figsize=(6.4, 4.8*.75))
        regions.boundary.plot(ax=ax, color='black', alpha=0.5)
        BAs.plot(ax=ax, column='Duration', markersize=BAs['Capacity']*vis_scale, cmap=cmap, edgecolor='black', norm=norm, legend=True, legend_kwds={"label": 'Energy (GWh)', "fmt": "{:.0f}"})
        cx.add_basemap(ax, alpha=0.5, crs=regions.crs, attribution=False)

        ax.axis('off')

        legend_elements = [
            Line2D([0], [0], marker='o', color='w', label=f"{int(i - cap_step)}-{int(i)}", markerfacecolor='black',
                   markersize=(i*vis_scale) ** 0.5) for i in range(cap_step, int(max_capacity) + cap_step, cap_step)]

        ax.legend(handles=legend_elements, ncol=1, title='Capacity (GW)', labelspacing=1.2, bbox_to_anchor=(1.7, 1))

        plt.tight_layout()

        plt.savefig(f'visuals/map_composite_{self.scenario}.{self.imagetype}', bbox_inches='tight')
        plt.show()


if __name__ == '__main__':
    image_type = 'svg'

    vs = Visuals('Y2001', 'Y2001_Point_existing', image_type)
    # vs.map_composite()
    vs.map_input('load_shed')
    vs.map_input('curtailment')


    compare_scenarios = ['Y2001', 'Y2005', 'Y2010', 'Y2015']
    compare_scenario_file_names = ['Y2001_Point_existing', 'Y2005_Point_existing', 'Y2010_Point_existing', 'Y2015_Point_existing']

    cvs = ComparisonVisuals(compare_scenarios, compare_scenario_file_names, image_type)
    # cvs.aggregate_numbers() #good
    # cvs.map_composite() #good
    # cvs.scatter_technologies() #good