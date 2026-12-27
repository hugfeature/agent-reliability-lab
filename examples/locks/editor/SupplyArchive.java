class SupplyArchive {
    void archive(Supply supply) {
        repository.save(supply);
    }
}
