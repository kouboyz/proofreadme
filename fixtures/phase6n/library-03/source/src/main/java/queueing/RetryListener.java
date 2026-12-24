package queueing;

public interface RetryListener { void retry(String request, int count); }
