package queueing;

public abstract class WorkQueue {
    public abstract void enqueue(String request);
    public abstract String dequeue();
}
