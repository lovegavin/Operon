
from src.core import Form
from src.task.step.base import Step
from src.task.step.steps._b89_common import matrix, named_column, table

class GcnNodeClassifierStep(Step):
    parameters_file = "gcn_node_classifier.GcnNodeClassifierStep.parameters.json"

    definition = {'id': 'gcn_node_classifier', 'version': '1.0.0', 'title': 'GCN node classifier', 'description': 'Two-layer graph convolutional network for semi-supervised node classification on a synthetic homophilous graph.', 'category': 'Machine Learning', 'kind': 'operator', 'protocol_version': 3, 'protocol_revision': '3.7', 'inputs_arity': 2, 'output_parameter': 'output', 'outputs': [], 'contracts': {'version': 1, 'inputs': [{'version': 1, 'numeric': True, 'ndim': 2, 'dims': [{'param': 'row_dim', 'default': 'row'}, {'param': 'field_dim', 'default': 'field'}], 'labels': [], 'parallel': []}, {'version': 1, 'numeric': True, 'ndim': 2, 'dims': [{'param': 'row_dim', 'default': 'row'}, {'param': 'field_dim', 'default': 'field'}], 'labels': [], 'parallel': []}], 'output': {'mode': 'declare', 'schema': {'ndim': 2, 'numeric': True, 'info_open': True, 'axis_info_open': True}}}, 'resources': {'memory_modes': ['full'], 'supports_cuda': False, 'estimate': 'estimate_memory'}, 'data_formats': {'inputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}, {'logical_type': 'form', 'representations': ['form'], 'metadata': {}}], 'outputs': [{'logical_type': 'form', 'representations': ['form'], 'metadata': {}}]}}

    def run(self, ctx, inputs):
        import numpy as np
        import torch
        import torch.nn as nn

        params = ctx.step_params
        node_form = inputs[0]
        X = matrix(node_form)
        edge = np.asarray(inputs[1].data, dtype=int)
        label_column = str(params["label_column"])
        field_dim = str(params.get("field_dim", "field"))
        y = named_column(node_form, label_column).astype(int)

        # The label column is looked up by name; the previous implementation
        # hard-coded X[:, :-1] and silently mis-read any table whose label was
        # not the physically last column.  Features are every other column.
        labels_by_field = node_form.labels.get(field_dim, {})
        if label_column in labels_by_field:
            label_index = int(labels_by_field[label_column])
        else:
            label_index = X.shape[1] - 1
        feature_indices = [i for i in range(X.shape[1]) if i != label_index]
        feat = np.asarray(X[:, feature_indices], dtype=np.float64)
        n, f = feat.shape
        if n < 3 or f < 1:
            raise ValueError("gcn_node_classifier: at least 3 nodes with one feature are required")

        if edge.size:
            if int(edge.min()) < 0 or int(edge.max()) >= n:
                raise ValueError("gcn_node_classifier: edge endpoints must be in [0, n_nodes)")
        else:
            raise ValueError("gcn_node_classifier: the edge table is empty")

        # Classic GCN preprocessing: standardise every feature column before the
        # first layer.  The original code fed raw columns whose scales span
        # 0.7..1683 straight into Adam at lr=0.05 and collapsed to chance level.
        mean = feat.mean(axis=0)
        std = feat.std(axis=0)
        std[std == 0.0] = 1.0
        feat = (feat - mean) / std

        classes = np.unique(y)
        if classes.size < 2:
            raise ValueError("gcn_node_classifier: at least two classes are required")
        class_index = {int(label): index for index, label in enumerate(classes.tolist())}
        targets = np.asarray([class_index[int(label)] for label in y], dtype=np.int64)

        a = torch.zeros(n, n)
        for u, v in edge:
            a[int(u), int(v)] = 1.0
            a[int(v), int(u)] = 1.0
        a = a + torch.eye(n)
        d = a.sum(dim=1).sqrt()
        ahat = a / d.unsqueeze(1) / d.unsqueeze(0)
        x = torch.tensor(feat, dtype=torch.float32)
        labels = torch.tensor(targets, dtype=torch.long)

        class GCN(nn.Module):
            def __init__(self):
                super().__init__()
                self.w1 = nn.Linear(f, params["hidden"])
                self.w2 = nn.Linear(params["hidden"], int(classes.size))

            def forward(self, x):
                h = torch.relu(ahat @ self.w1(x))
                return ahat @ self.w2(h)

        torch.manual_seed(int(params["seed"]))
        model = GCN()
        opt = torch.optim.Adam(model.parameters(), lr=float(params["learning_rate"]))
        loss_fn = nn.CrossEntropyLoss()
        for _ in range(int(params["epochs"])):
            opt.zero_grad()
            logits = model(x)
            loss = loss_fn(logits, labels)
            loss.backward()
            opt.step()
        with torch.no_grad():
            logits = model(x)
            pred = logits.argmax(dim=1)
            acc = float((pred == labels).float().mean())
            ce = float(loss_fn(logits, labels))
        n_params = sum(p.numel() for p in model.parameters())
        out = table({"accuracy": [acc], "log_loss": [ce], "n_nodes": [n], "n_edges": [len(edge)],
                     "n_classes": [int(classes.size)], "n_params": [n_params]},
                    ["accuracy", "log_loss", "n_nodes", "n_edges", "n_classes", "n_params"])
        out.info.update({
            "label_column": label_column,
            "classes": [int(value) for value in classes.tolist()],
            "feature_preprocessing": "zscore",
            "adjacency": "D^-1/2 (A + I) D^-1/2",
            "hidden": int(params["hidden"]),
            "epochs": int(params["epochs"]),
            "learning_rate": float(params["learning_rate"]),
            "seed": int(params["seed"]),
        })

        ctx[params["output"]] = out
