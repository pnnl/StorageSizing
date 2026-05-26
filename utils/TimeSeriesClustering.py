from sklearn_extra.cluster import KMedoids
import numpy as np


class Feature:
    def __init__(self, input):
        """
        Class for a data feature (e.g. load). Provides functionality for normalization and proper reshaping.

        :param input: feature of interest
        """
        self.data = np.copy(input) #manipulate this one
        self.raw = np.copy(input)

        self.reduction_method = None
        self.normalization_method = None

    def reshape(self):
        """
        Reshapes the input into the proper shape
        """
        #reshape the feature from 8760 to 365x24
        self.data = self.data.reshape((365, 24, -1))
        self.raw = self.raw.reshape((365, 24, -1))
        return self

    def normalize(self):
        """
        Normalizes the input using 0-1 normalization
        """
        if (self.data.max() == 0) and (self.data.min() == 0):
            return self
        self.reconstruction = [self.data.min(), self.data.max()-self.data.min()]
        self.data = self.data - self.data.min()
        self.data = self.data / self.data.max()

class Cluster:
    def __init__(self, data, n_clusters):
        """
        Class for clustering the data and returning representative days.

        :param data: Normalized, properly shaped array of data to cluster on.
        :param n_clusters: number of clusters to return (i.e. number of representative days)
        """
        self.data = data
        self.n_clusters = n_clusters
        self.n_features = data.shape[2]

        if self.data.ndim != 3:
            raise Exception('Wrong data shape')

        self.data = self.data.reshape((365, -1))

    def fit(self):
        """
        Fit the clusters using k-medoids
        """
        kmedoids = KMedoids(n_clusters=self.n_clusters).fit(self.data)
        self.centers = kmedoids.cluster_centers_
        self.labels = kmedoids.labels_
        self.weights = [sum(kmedoids.labels_ == c) for c in range(self.n_clusters)]

        return self
    def get_rep(self):
        """
        Identify the indices (i.e. the representative days) corresponding to the cluster centers
        """
        dists = np.linalg.norm(self.centers[:, np.newaxis, :] - self.data, axis = 2)
        self.center_idx = np.argmin(dists, 1)
        self.centers = self.centers.reshape((self.n_clusters, 24, self.n_features))

        return self