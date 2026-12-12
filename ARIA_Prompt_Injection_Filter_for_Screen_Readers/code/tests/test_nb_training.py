import numpy as np
from scipy.sparse import csr_matrix

from d2_dev.nb_training import log_ratio, measure


def test_nb_ratio_direction_and_shape_preservation():
    x = csr_matrix([[10., 1., 7.], [1., 10., 3.]])
    ratio = log_ratio(x, [1, 0], [1., 1.], shape_width=1)
    assert ratio[0] > 0 and ratio[1] < 0
    assert ratio[2] == 1
    assert np.isfinite(ratio).all()


def test_small_source_failure_not_pooled_away():
    rows = [{"source": "tiny", "label": 1}, {"source": "large", "label": 1},
            {"source": "thunderbird_ui", "label": 0}, {"source": "captions", "label": 0}]
    result = measure(rows, [.1, .9, .1, .1], .5)
    assert result["sources_at90"] == 1 and result["sources"] == 2
    assert result["minimum_recall"] == 0
