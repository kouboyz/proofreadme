package cutting;

public abstract class WasteEstimator {
    public abstract double estimate(ClothSize cloth, CutPattern[] layout);
}
