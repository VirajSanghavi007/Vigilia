import torch
from torch import Tensor, nn
from torch.nn import functional as F


class MeanLayer(nn.Module):
    def __init__(self, in_features: int, hidden: int):
        super().__init__()
        self.root = nn.Linear(in_features, hidden)
        self.neighbor = nn.Linear(in_features, hidden, bias=False)
        self.norm = nn.LayerNorm(hidden)

    def forward(self, features: Tensor, predecessors: Tensor) -> Tensor:
        padded = F.pad(features, (0, 0, 1, 0))
        context = F.embedding_bag(predecessors, padded, mode="mean", padding_idx=0)
        return F.gelu(self.norm(self.root(features) + self.neighbor(context)))


class TransactionGNN(nn.Module):
    def __init__(self, feature_count: int, hidden: int):
        super().__init__()
        self.first = MeanLayer(feature_count + 1, hidden)
        self.second = MeanLayer(hidden, hidden)
        self.head = nn.Linear(hidden, 1)

    def encode(self, features: Tensor, predecessors: Tensor, masked: Tensor | None = None) -> Tensor:
        indicator = features.new_zeros((len(features), 1)) if masked is None else masked[:, None].to(features.dtype)
        inputs = torch.cat([features, indicator], dim=1)
        return self.second(self.first(inputs, predecessors), predecessors)

    def forward(self, features: Tensor, predecessors: Tensor) -> Tensor:
        return self.head(self.encode(features, predecessors)).squeeze(-1)
